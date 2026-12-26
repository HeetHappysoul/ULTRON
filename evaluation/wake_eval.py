"""Test hands-free mode on one continuous recording: talk, silence and wake words.

    python evaluation/wake_eval.py [--no-hints]

Computer voices only, played into memory. No microphone or speaker is used.
"""

import argparse
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from voice_eval import ROOT, VOICES, synthesize

CALLS = [
    "ultron what time is it",
    "hey ultron open notepad",
    "ultron mute",
    "hey ultron set a timer for ten minutes",
    "okay ultron next song",
    "ultron take a screenshot",
    "ultron lock my computer",
    "hey ultron how much battery is left",
    "ultron open brave",
    "hey ultron search youtube for lofi music",
]
TALK = [
    "what time is the match tomorrow",
    "i told him to open the window",
    "we watched the ultron movie last night",
    "can you close the door please",
    "the electron moves around the nucleus",
    "play the next song",
    "take a screenshot and send it to me",
    "i will try and lock my computer before lunch",
    "mute",
    "all true and nobody believed it",
]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--no-hints", dest="hints", action="store_false")
    args = parser.parse_args()

    from ultron.assistant import key_terms
    from ultron.config import load_config
    from ultron.stt import MoonshineSTT
    from ultron.wake import Segmenter, after_wake_word

    config = load_config(ROOT / "config.toml")
    terms = key_terms(config) if args.hints else ()
    stt = MoonshineSTT(config.stt, models_root=ROOT, key_terms=terms)
    stt.load()
    rng = np.random.default_rng(7)

    for hiss in (0.001, 0.01):
        woke = false_wakes = pieces = 0
        for voice in VOICES:
            segmenter = Segmenter()
            for is_call, phrases in ((True, CALLS), (False, TALK)):
                for phrase in phrases:
                    gap = np.zeros(16000, dtype=np.float64)
                    speech = synthesize(phrase, voice).astype(np.float64)
                    audio = np.concatenate([gap, speech, gap])
                    audio += rng.normal(0, hiss * 32768, audio.size)
                    audio = np.clip(audio, -32768, 32767).astype(np.int16)
                    size = segmenter.frame_size
                    texts = []
                    for start in range(0, len(audio) - size, size):
                        clip = segmenter.feed(audio[start : start + size])
                        if clip is not None:
                            texts.append(stt.transcribe(clip).text)
                    pieces += len(texts)
                    heard = any(after_wake_word(text) is not None for text in texts)
                    woke += is_call and heard
                    false_wakes += (not is_call) and heard
                    if heard != is_call:
                        print(f"  {voice} hiss={hiss}: {phrase!r} heard {texts}")
        total = len(VOICES) * len(CALLS)
        print(
            f"hiss {hiss}: woke {woke}/{total}, woke by mistake {false_wakes}/{total}, "
            f"{pieces} pieces from {2 * total} sentences"
        )


if __name__ == "__main__":
    main()
