"""Test hands-free mode with your own voice (see record_my_voice.py).

    python evaluation/my_wake_eval.py

Joins your recorded "Ultron" with your other recordings, after other talk or silence, and
plays the result through the real listening code. No microphone is used.
"""

import json
import threading
from collections import Counter
from dataclasses import replace

import numpy as np
from record_my_voice import ROOT, WAKE_FOLDER, _file
from voice_eval import load_sets, simplify, synthesize

from ultron.app import Session, load_meaning
from ultron.apps import load_catalog
from ultron.assistant import Assistant, key_terms, second_terms
from ultron.config import load_config
from ultron.executor import Executor, _DryRunOnlyBackend
from ultron.speech import SilentSpeaker
from ultron.stt import MoonshineSTT, load_wav_int16
from ultron.wake import Segmenter, loudness

RATE = 16000
_ULTRON_LINE = 29  # "Ultron, open YouTube"
_ULTRON_END = 1.06
_COMMANDS = (3, 4, 9, 12, 15, 19, 23, 24, 25, 27)  # position in my_sentences.json
_BEFORE = (None, 0.15, 0.3, 0.5, 0.9)  # seconds between other talk and "Ultron"
_WAYS = (("normal", 1.0, 1.0), ("soft", 0.3, 1.0), ("fast", 1.0, 1.1), ("slow", 1.0, 0.92))


def trim(clip: np.ndarray) -> np.ndarray:
    levels = [loudness(clip[i : i + 320]) for i in range(0, len(clip) - 320, 320)]
    loud = [i for i, level in enumerate(levels) if level > 0.04 * max(levels)]
    return clip[loud[0] * 320 : (loud[-1] + 2) * 320].astype(np.float64)


def silence(seconds: float) -> np.ndarray:
    return np.zeros(int(seconds * RATE))


class Listener:
    """The hands-free loop without a microphone."""

    def __init__(self) -> None:
        config = load_config(ROOT / "config.toml")
        config = replace(config, executor=replace(config.executor, dry_run=True))
        catalog = load_catalog()
        stt = MoonshineSTT(
            config.stt,
            models_root=ROOT,
            key_terms=key_terms(config),
            second_terms=second_terms(config),
        )
        stt.load()
        self.heard: list[str] = []
        first = stt.transcribe

        def _remember(clip: np.ndarray):
            result = first(clip)
            self.heard.append(result.text)
            return result

        stt.transcribe = _remember
        executor = Executor(_DryRunOnlyBackend(), config, threading.Event(), catalog=catalog)
        self._make = lambda: Assistant(
            config, executor, catalog=catalog, meaning=self._meaning
        )
        self._meaning = load_meaning(config)
        self._stt = stt
        self._noise = np.random.default_rng(5)

    def play(self, audio: np.ndarray) -> list:
        """Return every reply to a stretch of sound."""
        audio = np.concatenate([silence(0.7), audio, silence(1.0)])
        audio = audio + self._noise.normal(0, 15, audio.size)
        samples = np.clip(audio, -32768, 32767).astype(np.int16)
        session = Session(self._make(), SilentSpeaker(), stt=self._stt, out=lambda _line: None)
        segmenter, replies = Segmenter(), []
        self.heard.clear()
        size = segmenter.frame_size
        for start in range(0, len(samples) - size, size):
            clip = segmenter.feed(samples[start : start + size])
            if clip is not None:
                reply = session.on_clip(clip, ambient=True)
                if reply is not None:
                    replies.append(reply)
        return replies


def fresh(listener: Listener) -> None:
    """Lines recorded only for hands-free mode, played exactly as they were said."""
    path = ROOT / "evaluation/my_wake_sentences.json"
    lines = json.loads(path.read_text(encoding="utf-8"))
    ready = [n for n in range(len(lines)) if _file(n, WAKE_FOLDER).exists()]
    if not ready:
        print("No hands-free lines yet: python evaluation/record_my_voice.py --wake\n")
        return
    good = 0
    for number in ready:
        replies = listener.play(load_wav_int16(_file(number, WAKE_FOLDER))[0].astype(np.float64))
        actions = [a.to_dict() for reply in replies for a in reply.actions]
        right = simplify(actions) == simplify(lines[number]["expect"])
        good += right
        print(f"  {'ok  ' if right else 'MISS'} {lines[number]['say']:50}{listener.heard}")
    print(f"  hands-free lines right: {good} of {len(ready)}\n")


def main() -> None:
    sentences = json.loads((ROOT / "evaluation/my_sentences.json").read_text(encoding="utf-8"))
    clips = [trim(load_wav_int16(_file(n))[0]) for n in range(len(sentences))]
    line = load_wav_int16(_file(_ULTRON_LINE))[0]
    ultron = trim(line[: int(_ULTRON_END * RATE)])
    listener = Listener()
    fresh(listener)

    print('Your "Ultron", then a command:')
    total: Counter[str] = Counter()
    misses: list[str] = []
    long_talk = np.concatenate([part for n in range(8) for part in (clips[n], silence(0.12))])
    for before in (*_BEFORE, "long"):
        for how, level, speed in _WAYS:
            name = np.interp(np.arange(0, len(ultron) - 1, speed), np.arange(len(ultron)), ultron)
            good = 0
            for index, number in enumerate(_COMMANDS):
                parts = [name * level, silence(0.08 + 0.2 * (index % 2)), clips[number]]
                if before == "long":
                    parts = [long_talk, silence(0.3), *parts]
                elif before is not None:
                    parts = [clips[(number + 6) % 28], silence(before), *parts]
                replies = listener.play(np.concatenate(parts))
                want = simplify(sentences[number]["expect"])
                got = [simplify([a.to_dict() for a in reply.actions]) for reply in replies]
                if want in got:
                    good += 1
                else:
                    misses.append(f"{before} {how}: {sentences[number]['say']!r} {listener.heard}")
            total["good"] += good
            total["all"] += len(_COMMANDS)
            seconds = len(long_talk) / RATE
            place = {None: "after silence", "long": f"after {seconds:.0f} s of talk"}.get(
                before, f"{before} s after other talk"
            )
            print(f"  {place:26}{how:8}{good}/{len(_COMMANDS)}", flush=True)
    print(f"  heard {total['good']} of {total['all']}\n")

    talk = [clip for number, clip in enumerate(clips) if number != _ULTRON_LINE]
    names = [item["say"] for item in sentences[:_ULTRON_LINE]]
    sets = load_sets()
    said = [p["say"] for items in sets.values() for p in items if p.get("expect") == []]
    # Commands meant for someone else: everything is right except the name.
    said += [p["say"] for p in sets["blind_4"] + sets["blind_3"] if p["expect"]]
    said = [text for text in dict.fromkeys(said) if "ultron" not in text.lower()]
    for text in said:
        talk.append(trim(synthesize(text, "David" if len(talk) % 2 else "Zira")))
        names.append(text)
    woke = []
    for start in range(0, len(talk) - 2, 3):
        group = talk[start : start + 3]
        gap = silence((0.2, 0.5, 0.9)[start % 3])
        joined = np.concatenate([group[0], gap, group[1], gap, group[2]])
        if replies := listener.play(joined):
            woke.append((names[start : start + 3], listener.heard[:], replies[0].text))
    print(f"Woke by mistake: {len(woke)} times in {len(talk)} sentences without the name")
    for item in woke:
        print("  ", item)
    print("\nMissed:")
    for miss in misses[:30]:
        print("  ", miss)


if __name__ == "__main__":
    main()
