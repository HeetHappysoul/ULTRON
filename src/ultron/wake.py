"""Hands-free listening: find where speech starts and ends, then check for "Ultron".

Everything runs on this PC. Sound that does not start with the wake word is
transcribed, thrown away and never written to disk.
"""

import queue
import re
import sys
from collections import deque
from difflib import SequenceMatcher
from typing import Any, Self

import numpy as np
from numpy.typing import NDArray

from ultron.sounds import compare_sounds, sound_key

FRAME_MS = 30
_LAST_WORDS_MS = 4500
_PAUSE_MS = 120
_WAKE_WORD = "ultron"
_MAX_START_FLOOR = 0.03  # talking during start-up must not count as background
_WAKE_SCORE = 0.8
CALLED = 0.75  # Sounds enough like the name, if a command follows.
MAYBE_CALLED = 0.5  # Worth a second listen, if a command follows.
_NAME_WORDS = 4  # "Ultron" was heard as up to this many words: "pile of drone".
_WAKE_KEY = sound_key(_WAKE_WORD)
_WORD_RE = re.compile(r"[\w’']+", re.UNICODE)
_GREETING_RE = re.compile(r"^(?:hey|hi|hello|ok|okay|a)\b[\s,.!]*", re.IGNORECASE)
_FIRST_WORD_RE = re.compile(r"^([\w’']+)[\s,.!?:;-]*", re.UNICODE)


def after_wake_word(text: str) -> str | None:
    """Return what follows "Ultron", '' if nothing does, or None without it."""
    rest = _GREETING_RE.sub("", text.strip(), count=1)
    match = _FIRST_WORD_RE.match(rest)
    if not match:
        return None
    heard = match[1].lower()
    if SequenceMatcher(None, heard, _WAKE_WORD, autojunk=False).ratio() < _WAKE_SCORE:
        return None
    return rest[match.end() :].strip()


def hidden_calls(text: str) -> list[tuple[float, str]]:
    """Other places where the name may be: (how sure, what follows), best first.

    Covers "what a day. Ultron, open Paint", and a misheard name, such as "I'll run open
    settings". The caller must check that a real command follows.
    """
    best: dict[str, float] = {}
    words = list(_WORD_RE.finditer(text))
    for last, word in enumerate(words):
        rest = text[word.end() :].lstrip(" ,.!?:;-")
        if not rest:
            continue
        spelled = SequenceMatcher(None, word[0].lower(), _WAKE_WORD, autojunk=False).ratio()
        score = 1.0 if spelled >= _WAKE_SCORE else 0.0
        for first in range(max(0, last - _NAME_WORDS + 1), last + 1):
            said = text[words[first].start() : word.end()]
            score = max(score, compare_sounds(sound_key(said), _WAKE_KEY))
        if score >= MAYBE_CALLED:
            best[rest] = score
    return [(score, rest) for rest, score in sorted(best.items(), key=lambda x: -x[1])]


def loudness(frame: NDArray[np.int16]) -> float:
    """Average loudness (RMS) from 0.0 to 1.0."""
    if frame.size == 0:
        return 0.0
    samples = frame.astype(np.float64) / 32768.0
    return float(np.sqrt(np.mean(samples * samples)))


def last_words(clip: NDArray[np.int16], sample_rate: int = 16000) -> NDArray[np.int16] | None:
    """The end of a long recording, from the first pause in its last seconds.

    "...and then she left. Ultron, open Paint" is heard better without the first part.
    Returns None if there is no such pause.
    """
    size = sample_rate * FRAME_MS // 1000
    levels = [loudness(clip[i : i + size]) for i in range(0, len(clip) - size, size)]
    if not levels:
        return None
    quiet = 0.1 * max(levels)
    earliest = max(1, len(levels) - _LAST_WORDS_MS // FRAME_MS)
    run = 0
    for index, level in enumerate(levels):
        if level < quiet:
            run += 1
            continue
        paused = run >= _PAUSE_MS // FRAME_MS
        run = 0
        if paused and index >= earliest:
            return clip[max(0, index - 2) * size :]
    return None


class Segmenter:
    """Cut a stream of small frames into utterances using loudness.

    The background level is learned while nobody speaks, so a fan or air
    conditioner raises the bar instead of triggering it.
    """

    def __init__(
        self,
        sample_rate: int = 16000,
        *,
        ratio: float = 3.0,
        min_level: float = 0.008,
        start_ms: int = 90,
        end_ms: int = 700,
        pre_roll_ms: int = 300,
        min_speech_ms: int = 250,
        max_ms: int = 12000,
        learn_ms: int = 500,
    ) -> None:
        self.frame_size = sample_rate * FRAME_MS // 1000
        self._ratio = ratio
        self._min_level = min_level
        self._start = start_ms // FRAME_MS
        self._end = end_ms // FRAME_MS
        self._min_speech = min_speech_ms // FRAME_MS
        self._max = max_ms // FRAME_MS
        self._pre_roll: deque[NDArray[np.int16]] = deque(maxlen=pre_roll_ms // FRAME_MS)
        self._floor = min_level / ratio
        self._learn = learn_ms // FRAME_MS
        self._first_levels: list[float] = []
        self.reset()

    def reset(self) -> None:
        """Forget the current utterance but keep the learned background level."""
        self._pre_roll.clear()
        self._frames: list[NDArray[np.int16]] = []
        self._levels: list[float] = []
        self._loud = 0
        self._quiet = 0
        self._speech = 0

    @property
    def speaking(self) -> bool:
        """True while an utterance is being collected."""
        return bool(self._frames)

    def feed(self, frame: NDArray[np.int16]) -> NDArray[np.int16] | None:
        """Add one frame. Returns the whole utterance once the speaker stops."""
        level = loudness(frame)
        if len(self._first_levels) < self._learn:
            # Measure the room first. Without this, hiss at start-up counts as speech.
            self._first_levels.append(level)
            self._floor = min(float(np.median(self._first_levels)), _MAX_START_FLOOR)
            self._pre_roll.append(frame)
            return None
        is_loud = level > max(self._min_level, self._floor * self._ratio)

        if not self._frames:
            self._pre_roll.append(frame)
            self._loud = self._loud + 1 if is_loud else 0
            # Learn quickly when it gets quieter and slowly when it gets louder.
            speed = 0.2 if level < self._floor else 0.02
            self._floor += speed * (level - self._floor)
            if self._loud >= self._start:
                self._frames = list(self._pre_roll)
                self._levels = [loudness(past) for past in self._frames]
                self._speech = self._loud
                self._quiet = 0
            return None

        self._frames.append(frame)
        self._levels.append(level)
        if is_loud:
            self._speech += 1
            self._quiet = 0
        else:
            self._quiet += 1
        too_long = len(self._frames) >= self._max
        if self._quiet < self._end and not too_long:
            return None

        if too_long and self._quiet < self._end:
            return self._cut_long_talk()
        clip = np.concatenate(self._frames)
        enough = self._speech >= self._min_speech
        self.reset()
        return clip if enough else None

    def _cut_long_talk(self) -> NDArray[np.int16] | None:
        """Handle sound that never paused.

        Speech has quiet moments between words and a fan does not. Treating long talk as
        a fan made Ultron deaf to a command spoken right after it.
        """
        levels = np.array(self._levels)
        softest = float(np.percentile(levels, 10))
        if softest > 0.5 * float(np.median(levels)):
            self._floor = max(self._floor, float(np.median(levels)))
            clip = np.concatenate(self._frames)
            self.reset()
            return clip
        # Cut at the quietest moment near the end, and keep collecting after it.
        recent = len(levels) // 3
        cut = len(levels) - recent + int(np.argmin(levels[-recent:]))
        clip = np.concatenate(self._frames[:cut])
        self._frames, self._levels = self._frames[cut:], self._levels[cut:]
        self._speech, self._quiet = len(self._frames), 0
        return clip


class MicStream:
    """Continuous microphone frames on a queue (Windows only, lazy import)."""

    def __init__(self, sample_rate: int, frame_size: int) -> None:
        if sys.platform != "win32":
            raise RuntimeError("MicStream is only supported on Windows")
        import sounddevice as sd

        self.frames: queue.Queue[NDArray[np.int16]] = queue.Queue(maxsize=1000)
        self._stream = sd.InputStream(
            samplerate=sample_rate,
            channels=1,
            dtype="int16",
            blocksize=frame_size,
            callback=self._callback,
        )

    def _callback(self, indata: Any, _frames: int, _time: Any, _status: Any) -> None:
        try:
            self.frames.put_nowait(
                np.asarray(indata, dtype=np.int16).reshape(-1).copy()
            )
        except queue.Full:
            pass

    def clear(self) -> None:
        """Drop frames that are waiting, such as Ultron's own voice."""
        while True:
            try:
                self.frames.get_nowait()
            except queue.Empty:
                return

    def __enter__(self) -> Self:
        self._stream.start()
        return self

    def __exit__(self, *_exc: object) -> None:
        self._stream.stop()
        self._stream.close()
