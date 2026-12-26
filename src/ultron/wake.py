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

FRAME_MS = 30
_WAKE_WORD = "ultron"
_MAX_START_FLOOR = 0.03  # talking during start-up must not count as background
_WAKE_SCORE = 0.8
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


def loudness(frame: NDArray[np.int16]) -> float:
    """Average loudness (RMS) from 0.0 to 1.0."""
    if frame.size == 0:
        return 0.0
    samples = frame.astype(np.float64) / 32768.0
    return float(np.sqrt(np.mean(samples * samples)))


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
                self._speech = self._loud
                self._quiet = 0
            return None

        self._frames.append(frame)
        if is_loud:
            self._speech += 1
            self._quiet = 0
        else:
            self._quiet += 1
        too_long = len(self._frames) >= self._max
        if self._quiet < self._end and not too_long:
            return None

        clip = np.concatenate(self._frames)
        enough = self._speech >= self._min_speech
        if too_long:
            # Constant noise, not a command. Accept it as the new background level.
            self._floor = max(self._floor, level)
        self.reset()
        return clip if enough else None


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
