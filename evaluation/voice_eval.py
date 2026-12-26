"""Measure whole-command accuracy: computer voice -> speech-to-text -> action.

    python evaluation/voice_eval.py                 all phrase sets
    python evaluation/voice_eval.py --set blind_1     one set
    python evaluation/voice_eval.py --compare 4c28cea   also score an older router

The voices are the two built into Windows, played into memory (no speaker or
microphone). They are clearer than a real person in a real room, so treat the score
as an upper limit. The installed apps come from this PC, so the "apps" set and any
false matches can differ on another one.
"""

import argparse
import json
import subprocess
import sys
import types
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from statistics import median
from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from ultron.stt import MoonshineSTT

ROOT = Path(__file__).resolve().parent.parent
VOICES = ("David", "Zira")
NUMBERS = {
    word: str(number)
    for number, word in enumerate(
        "zero one two three four five six seven eight nine ten".split()  # noqa: SIM905
    )
}
NOISE_DB = 10  # speech is 10 dB louder than the added hiss


def load_sets() -> dict[str, list[dict]]:
    sets = json.loads((ROOT / "evaluation/phrases.json").read_text(encoding="utf-8"))
    for path in sorted((ROOT / "evaluation").glob("blind_*.json")):
        sets[path.stem] = json.loads(path.read_text(encoding="utf-8"))
    for name in ("apps", "boxes", "clicks"):
        path = ROOT / f"evaluation/{name}.json"
        sets[name] = json.loads(path.read_text(encoding="utf-8"))
    return sets


def synthesize(text: str, voice_name: str) -> np.ndarray:
    import win32com.client

    voice = win32com.client.Dispatch("SAPI.SpVoice")
    stream = win32com.client.Dispatch("SAPI.SpMemoryStream")
    stream.Format.Type = 18  # 16 kHz, 16-bit, mono
    for token in voice.GetVoices():
        if voice_name in token.GetDescription():
            voice.Voice = token
    voice.AudioOutputStream = stream
    voice.Speak(text)
    return np.frombuffer(bytes(stream.GetData()), dtype=np.int16)


def add_noise(clip: np.ndarray, seed: int) -> np.ndarray:
    samples = clip.astype(np.float64)
    level = np.sqrt(np.mean(samples**2)) / 10 ** (NOISE_DB / 20)
    noise = np.random.default_rng(seed).normal(0, level, samples.size)
    return np.clip(samples + noise, -32768, 32767).astype(np.int16)


def cut_end(clip: np.ndarray) -> np.ndarray:
    """End the clip where the voice ends, as letting go of a talk key does.

    Computer voices add a pause at the end. That hid a fault for a whole day: without the
    pause, the speech model lost the last word.
    """
    size = 320
    levels = [
        float(np.sqrt(np.mean(clip[i : i + size].astype(np.float64) ** 2)))
        for i in range(0, len(clip) - size, size)
    ]
    loud = [i for i, level in enumerate(levels) if level > 0.05 * max(levels)]
    return clip[: (loud[-1] + 1) * size]


def hear(stt: "MoonshineSTT", clip: np.ndarray, makes_sense) -> tuple[str, float, bool]:
    """Listen like the app does: a second time only if the first made no sense."""
    first = stt.transcribe(clip)
    if makes_sense(first.text):
        return first.text, first.stt_ms, False
    second = stt.listen_again(clip)
    total = first.stt_ms + second.stt_ms
    if second.text != first.text and makes_sense(second.text):
        return second.text, total, True
    return first.text, total, False


def simplify(actions: list[dict]) -> list[dict]:
    """Ignore what cannot be heard: case, punctuation, "four" or "4", a leading "the"."""
    keep = str.maketrans("", "", ".,!?'’\"-")

    def _plain(value: str) -> str:
        words = value.lower().translate(keep).split()
        if len(words) > 1 and words[0] == "the":
            words = words[1:]
        return " ".join(NUMBERS.get(word, word) for word in words)

    # "scope" only says where a search opens, which these sentences do not test.
    return [
        {key: _plain(value) for key, value in action.items() if key != "scope"}
        for action in actions
    ]


def old_router(ref: str):
    source = subprocess.run(
        ["git", "show", f"{ref}:src/ultron/router.py"],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8", check=True,
    ).stdout
    module = types.ModuleType("old_router")
    sys.modules["old_router"] = module
    exec(source, module.__dict__)  # noqa: S102 - our own code from our own history
    return module.RuleRouter()


def run_voice(job: tuple[str, bool, list[dict], str | None, bool, bool]) -> list[dict]:
    voice, noisy, phrases, ref, hints, use_meaning = job
    from ultron.app import load_meaning
    from ultron.apps import load_catalog
    from ultron.assistant import _NOT_UNDERSTOOD, key_terms, second_terms
    from ultron.config import load_config
    from ultron.stt import MoonshineSTT
    from ultron.understand import Understander, is_risky

    config = load_config(ROOT / "config.toml")
    catalog = load_catalog()
    terms = key_terms(config) if hints else ()
    stt = MoonshineSTT(config.stt, models_root=ROOT, key_terms=terms, second_terms=second_terms(config))
    stt.load()
    understander = Understander.from_config(
        config, catalog, load_meaning(config) if use_meaning else None
    )
    old = old_router(ref) if ref else None
    rows = []
    for index, phrase in enumerate(phrases):
        clip = cut_end(synthesize(phrase["say"], voice))
        if noisy:
            clip = add_noise(clip, index)
        heard, took_ms, again = hear(
            stt, clip, lambda t: understander.understand(t).status not in _NOT_UNDERSTOOD
        )
        meant = understander.understand(heard)
        asks = meant.status == "ask" or (again and any(map(is_risky, meant.actions)))
        actions = [action.to_dict() for action in meant.actions]
        want = simplify(phrase["expect"])
        right = simplify(actions) == want
        if meant.status == "ok" and not asks:
            result = "right" if right else "wrong"
        elif asks:
            result = "asked" if right else "asked_wrong"
        else:
            result = "missed" if want else "right"
        row = {
            "set": phrase["set"], "voice": voice, "noisy": noisy, "say": phrase["say"],
            "heard": heard, "stt_ms": took_ms, "command": bool(want),
            "result": result, "status": meant.status, "got": actions,
        }
        if old:
            routed = old.route(heard).action
            got = [] if routed is None or routed.kind == "none" else [routed.to_dict()]
            row["old_right"] = simplify(got) == want
        rows.append(row)
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--set", choices=tuple(load_sets()))
    parser.add_argument("--compare", metavar="COMMIT")
    parser.add_argument("--no-meaning", dest="meaning", action="store_false")
    parser.add_argument("--no-hints", dest="hints", action="store_false")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    phrases = [
        {**phrase, "set": name}
        for name, items in load_sets().items()
        if args.set in (None, name)
        for phrase in items
    ]
    jobs = [
        (voice, noisy, phrases, args.compare, args.hints, args.meaning) for voice in VOICES for noisy in (False, True)
    ]
    with ProcessPoolExecutor(max_workers=2) as pool:
        rows = [row for part in pool.map(run_voice, jobs) for row in part]

    for name in dict.fromkeys(row["set"] for row in rows):
        for noisy in (False, True):
            part = [r for r in rows if r["set"] == name and r["noisy"] is noisy]
            commands = [r for r in part if r["command"]]
            chat = [r for r in part if not r["command"]]
            count = lambda items, *kinds: sum(r["result"] in kinds for r in items)
            line = (
                f"{name:9} {'noisy' if noisy else 'clean'}  commands "
                f"{count(commands, 'right')}/{len(commands)} right, "
                f"{count(commands, 'asked')} asked first, "
                f"{count(commands, 'missed', 'asked_wrong')} missed, "
                f"{count(commands, 'wrong')} wrong action | chat acted on: "
                f"{count(chat, 'wrong')}/{len(chat)}, asked: {count(chat, 'asked_wrong')}"
            )
            if args.compare:
                line += f" | old: {sum(r['old_right'] for r in commands)}/{len(commands)}"
            print(line)
    times = sorted(row["stt_ms"] for row in rows)
    print(f"speech-to-text: median {median(times):.0f} ms, slowest {times[-1]:.0f} ms")
    print("\nNot right:")
    for row in rows:
        if row["result"] != "right":
            print(
                f"  {row['set']}/{row['voice']}/{'noisy' if row['noisy'] else 'clean'} "
                f"{row['result']}: {row['say']!r} heard {row['heard']!r} -> {row['got']}"
            )
    if args.out:
        args.out.write_text(json.dumps(rows, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
