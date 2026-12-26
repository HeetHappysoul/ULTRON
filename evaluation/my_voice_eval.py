"""Score speech models on your own recordings (see record_my_voice.py).

    python evaluation/my_voice_eval.py [--arch small_streaming]
"""

import argparse
import json
from dataclasses import replace
from statistics import median

from record_my_voice import ROOT, _file
from voice_eval import simplify

from ultron.app import load_meaning
from ultron.apps import load_catalog
from ultron.assistant import key_terms
from ultron.config import load_config
from ultron.stt import MoonshineSTT, load_wav_int16
from ultron.understand import Understander, parse_answer


def judge(understander: Understander, heard: str, wanted: dict) -> str:
    if "answer" in wanted:
        return "right" if parse_answer(heard) is wanted["answer"] else "missed"
    meant = understander.understand(heard)
    same = simplify([a.to_dict() for a in meant.actions]) == simplify(wanted["expect"])
    if meant.status == "ok":
        return "right" if same else "WRONG"
    if meant.status == "ask":
        return "asked" if same else "asked wrong"
    return "missed"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--arch", default="small_streaming")
    args = parser.parse_args()
    config = load_config(ROOT / "config.toml")
    stt = MoonshineSTT(
        replace(config.stt, model_arch=args.arch), models_root=ROOT, key_terms=key_terms(config)
    )
    stt.load()
    understander = Understander.from_config(config, load_catalog(), load_meaning(config))
    path = ROOT / "evaluation/my_sentences.json"
    results, times = [], []
    for number, wanted in enumerate(json.loads(path.read_text(encoding="utf-8"))):
        if not _file(number).exists():
            continue
        heard = stt.transcribe(load_wav_int16(_file(number))[0])
        results.append(judge(understander, heard.text, wanted))
        times.append(heard.stt_ms)
        print(f"{results[-1]:12}{wanted['say']:40}{heard.text}")
    if results:
        good = results.count("right") + results.count("asked")
        print(f"\n{args.arch}: understood {good} of {len(results)}, median {median(times):.0f} ms")


if __name__ == "__main__":
    main()
