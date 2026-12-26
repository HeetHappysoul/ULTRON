"""Score Ultron on your own recordings (see record_my_voice.py).

    python evaluation/my_voice_eval.py            30 recordings as they are
    python evaluation/my_voice_eval.py --tough    also 7 harder versions of each
"""

import argparse
import json
from collections import Counter
from collections.abc import Callable
from statistics import median

import numpy as np
from record_my_voice import ROOT, _file
from voice_eval import hear, simplify

from ultron.app import load_meaning
from ultron.apps import load_catalog
from ultron.assistant import _NOT_UNDERSTOOD, key_terms, second_terms
from ultron.config import load_config
from ultron.stt import MoonshineSTT, load_wav_int16
from ultron.understand import Understander, is_risky, parse_answer

Clip = np.ndarray


def _level(clip: Clip) -> float:
    loud = clip[np.abs(clip) > 0.02 * np.abs(clip).max()]
    return float(np.sqrt(np.mean(loud**2)))


def harder_versions(clips: list[Clip]) -> dict[str, Callable[[Clip, int], Clip]]:
    """Ways a real room, voice or finger makes a recording worse."""
    rng = np.random.default_rng(11)

    def _hiss(clip: Clip, decibels: float) -> Clip:
        return clip + rng.normal(0, _level(clip) / 10 ** (decibels / 20), clip.size)

    def _speed(clip: Clip, factor: float) -> Clip:
        return np.interp(np.arange(0, len(clip) - 1, factor), np.arange(len(clip)), clip)

    def _others(clip: Clip, index: int) -> Clip:
        count = len(clips)
        voices = np.concatenate([clips[(index + 7) % count], clips[(index + 13) % count]])
        voices = np.resize(voices, clip.size)
        return clip + voices * _level(clip) / _level(voices) / 10 ** (15 / 20)

    return {
        "as recorded": lambda clip, _i: clip,
        "some hiss": lambda clip, _i: _hiss(clip, 15),
        "loud hiss": lambda clip, _i: _hiss(clip, 8),
        "far away": lambda clip, _i: clip * 0.08,
        "10% faster": lambda clip, _i: _speed(clip, 1.1),
        "8% slower": lambda clip, _i: _speed(clip, 0.92),
        "cut 60 ms early": lambda clip, _i: clip[:-960],
        "people talking": _others,
    }


def judge(understander: Understander, heard: str, wanted: dict, *, again: bool = False) -> str:
    if "answer" in wanted:
        return "right" if parse_answer(heard) is wanted["answer"] else "missed"
    meant = understander.understand(heard)
    same = simplify([a.to_dict() for a in meant.actions]) == simplify(wanted["expect"])
    asks = meant.status == "ask" or (again and any(map(is_risky, meant.actions)))
    if asks:
        return "asked" if same else "asked wrong"
    if meant.status == "ok":
        return "right" if same else "WRONG"
    return "missed"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tough", action="store_true")
    args = parser.parse_args()
    config = load_config(ROOT / "config.toml")
    stt = MoonshineSTT(
        config.stt,
        models_root=ROOT,
        key_terms=key_terms(config),
        second_terms=second_terms(config),
    )
    stt.load()
    understander = Understander.from_config(config, load_catalog(), load_meaning(config))
    path = ROOT / "evaluation/my_sentences.json"
    sentences = json.loads(path.read_text(encoding="utf-8"))
    numbers = [n for n in range(len(sentences)) if _file(n).exists()]
    if not numbers:
        print("Nothing recorded yet. Run record_my_voice.py first.")
        return
    clips = [load_wav_int16(_file(n))[0].astype(np.float64) for n in numbers]
    versions = harder_versions(clips)
    if not args.tough:
        versions = {"as recorded": versions["as recorded"]}

    everything: Counter[str] = Counter()
    times = []
    for name, change in versions.items():
        results: Counter[str] = Counter()
        for index, number in enumerate(numbers):
            wanted = sentences[number]
            clip = np.clip(change(clips[index], index), -32768, 32767).astype(np.int16)
            heard, took_ms, again = hear(
                stt,
                clip,
                lambda t, w=wanted: "answer" in w
                or understander.understand(t).status not in _NOT_UNDERSTOOD,
            )
            result = judge(understander, heard, wanted, again=again)
            results[result] += 1
            times.append(took_ms)
            if not args.tough or result not in ("right", "asked"):
                print(f"{result:12}{name:16}{wanted['say']:38}{heard}")
        everything += results
        good = results["right"] + results["asked"]
        print(f"--- {name}: understood {good} of {len(numbers)}\n")
    good = everything["right"] + everything["asked"]
    wrong = everything["WRONG"]
    print(f"Understood {good} of {everything.total()}, wrong action {wrong}, ", end="")
    print(f"median {median(times):.0f} ms")


if __name__ == "__main__":
    main()
