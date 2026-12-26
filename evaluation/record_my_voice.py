"""Record short sentences in your own voice, to test Ultron fairly.

    python evaluation/record_my_voice.py          record what is still missing
    python evaluation/record_my_voice.py --again   start over
    python evaluation/record_my_voice.py --wake    10 lines for hands-free mode

The recordings stay in the recordings folder on this PC, which git ignores.
"""

import argparse
import json
import queue
import threading
from contextlib import closing
from pathlib import Path

from ultron.audio import MicSource, PTTWorker, PushToTalk, save_wav
from ultron.config import load_config
from ultron.hotkeys import HotkeyListener
from ultron.wake import loudness

ROOT = Path(__file__).resolve().parent.parent
FOLDER = ROOT / "recordings/my_voice"
WAKE_FOLDER = ROOT / "recordings/my_wake"
_TOO_QUIET = 0.006


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--again", action="store_true")
    parser.add_argument("--wake", action="store_true")
    args = parser.parse_args()
    config = load_config(ROOT / "config.toml")
    name = "my_wake_sentences" if args.wake else "my_sentences"
    folder = WAKE_FOLDER if args.wake else FOLDER
    path = ROOT / f"evaluation/{name}.json"
    sentences = [item["say"] for item in json.loads(path.read_text(encoding="utf-8"))]
    todo = [n for n in range(len(sentences)) if args.again or not _file(n, folder).exists()]
    if not todo:
        print("All recorded already. Use --again to start over.")
        return

    clips: queue.Queue = queue.Queue()
    events: queue.Queue = queue.Queue()
    source = MicSource(config.audio.sample_rate, config.audio.channels)
    source.prepare()
    ptt = PushToTalk(source, config.audio)
    worker = PTTWorker(ptt, events, on_clip=clips.put, ignore_idle_cancel=True)
    key = config.audio.ptt_key.upper()
    print(f"\nHold {key}, wait for the beep, read the line in your normal voice, let go.")
    print("Said it wrong? Let go, then press Esc to do that line again. Ctrl+C stops.\n")
    redo = threading.Event()
    with closing(source), worker, HotkeyListener(config.audio.ptt_key, events, redo):
        position = 0
        while position < len(todo):
            number = todo[position]
            print(f"  {number + 1:2}/{len(sentences)}   {sentences[number]}", flush=True)
            clip = None
            while clip is None:
                if redo.is_set():
                    redo.clear()
                    if position > 0:
                        position -= 1
                        number = todo[position]
                        print(f"  again   {sentences[number]}", flush=True)
                too_long = ptt.check_timeout()
                try:
                    clip = too_long if too_long is not None else clips.get(timeout=0.05)
                except queue.Empty:
                    continue
            if loudness(clip) < _TOO_QUIET:
                print("          Too quiet, please try that one again.")
                continue
            save_wav(_file(number, folder), clip, config.audio.sample_rate)
            print(f"          saved, {len(clip) / 16000:.1f} s (mic ready in {ptt.mic_ms:.0f} ms)")
            position += 1
    print("\nDone. Thank you. Nothing was sent anywhere.")


def _file(number: int, folder: Path | None = None) -> Path:
    return (folder or FOLDER) / f"{number + 1:02}.wav"


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nStopped. Run it again to carry on from here.")
