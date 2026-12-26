import argparse
import json
import os
import queue
import re
import sys
import threading
import time
import unicodedata
import wave
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any, Protocol

import numpy as np
from numpy.typing import NDArray

from ultron.audio import MicSource, PTTWorker, PushToTalk
from ultron.config import Config, STTConfig, load_config
from ultron.executor import Executor, _DryRunOnlyBackend
from ultron.hotkeys import HotkeyListener
from ultron.router import RuleRouter

_TARGET_SAMPLE_RATE = 16000
_WARMUP_SAMPLES = _TARGET_SAMPLE_RATE // 2  # 0.5 s of silence at 16 kHz
_LISTEN_TIMEOUT_S = 30.0
_POLL_SLEEP_S = 0.02
# The model needs a pause after the last word to finish it. A talk key ends the recording
# without one: "open Paint" became "Open page". On 30 real recordings, adding silence took
# the score from 19 to 29. 0.3 and 0.6 seconds worked equally well.
_END_PAUSE = _TARGET_SAMPLE_RATE * 4 // 10
# How hard the second listen leans towards the expected words. On real failures 4 fixed 11
# of 19 with no wrong action. At 6 the model began to invent words.
_SECOND_LISTEN_BOOST = 4
_STRAY_YOU_RE = re.compile(r"^you\s+(?=[A-Z][a-z])")


class STTError(Exception):
    """Raised when speech-to-text loading, input, or transcription fails."""


@dataclass(frozen=True)
class TranscriptResult:
    """Result returned by an STTEngine transcription."""

    text: str
    engine: str
    stt_ms: float


class STTEngine(Protocol):
    """Speech-to-text engine interface."""

    def load(self) -> None: ...

    def transcribe(self, audio: NDArray[np.int16]) -> TranscriptResult: ...

    def listen_again(
        self, audio: NDArray[np.int16], *, lead_s: float = 0.0
    ) -> TranscriptResult: ...


def int16_to_float32(audio: NDArray[np.int16]) -> NDArray[np.float32]:
    """Convert int16 PCM samples to normalized float32 in [-1.0, 1.0)."""
    arr = np.asarray(audio, dtype=np.int16).reshape(-1)
    return (arr.astype(np.float32) / np.float32(32768.0)).astype(
        np.float32, copy=False
    )


def clean_transcript(text: str) -> str:
    """Strip surrounding whitespace and turn punctuation-only strings into ''.

    The model sometimes hears a stray "you" in the silence before a sentence, as in
    "you What time is it?". The capital letter after it shows where speech began.
    """
    stripped = _STRAY_YOU_RE.sub("", text.strip())
    if not stripped:
        return ""
    if all(unicodedata.category(ch).startswith("P") or ch.isspace() for ch in stripped):
        return ""
    return stripped


def load_wav_int16(path: Path) -> tuple[NDArray[np.int16], int]:
    """Read a mono 16-bit PCM WAV file into an int16 array and sample rate."""
    wav_path = Path(path)
    if not wav_path.is_file():
        raise STTError(f"WAV file not found: {wav_path}")
    try:
        with wave.open(str(wav_path), "rb") as wf:
            channels = wf.getnchannels()
            sampwidth = wf.getsampwidth()
            sample_rate = wf.getframerate()
            frames = wf.readframes(wf.getnframes())
    except (wave.Error, OSError) as exc:
        raise STTError(f"Failed to read WAV file {wav_path}: {exc}") from exc

    if channels != 1 or sampwidth != 2:
        raise STTError(
            f"Expected mono 16-bit PCM WAV, got channels={channels}, sampwidth={sampwidth}"
        )
    return np.frombuffer(frames, dtype=np.int16).copy(), sample_rate


def _create_moonshine_transcriber(
    stt_cfg: STTConfig, _models_dir: Path, boost: int | None = None
) -> Any:
    from moonshine_voice import ModelArch, Transcriber, get_model_for_language

    arch_key = stt_cfg.model_arch.strip().upper()
    try:
        arch = ModelArch[arch_key]
    except KeyError as exc:
        raise STTError(f"Unsupported Moonshine model_arch: {stt_cfg.model_arch!r}") from exc

    model_path, resolved_arch = get_model_for_language(stt_cfg.language, arch)
    options = None if boost is None else {"keyterm_boost": boost}
    return Transcriber(model_path=model_path, model_arch=resolved_arch, options=options)


class MoonshineSTT:
    """Offline CPU speech-to-text using Moonshine Voice (lazy-imported)."""

    def __init__(
        self,
        config: STTConfig | Config,
        models_root: Path | None = None,
        transcriber_factory: Callable[..., Any] | None = None,
        key_terms: Sequence[str] = (),
        second_terms: Sequence[str] = (),
    ) -> None:
        self._second_terms = tuple(second_terms)
        self._second: Any = None
        self._config = config.stt if isinstance(config, Config) else config
        self._models_root = models_root
        self._factory = transcriber_factory or _create_moonshine_transcriber
        self._key_terms = tuple(key_terms)
        self._transcriber: Any = None

    def load(self) -> None:
        """Load the Moonshine model into memory and run a 0.5 s warm-up once."""
        if self._transcriber is not None:
            return
        if self._config.engine != "moonshine":
            raise STTError(f"Unsupported STT engine: {self._config.engine!r}")

        raw_models_dir = Path(self._config.models_dir)
        if not raw_models_dir.is_absolute() and self._models_root is not None:
            models_dir = (self._models_root / raw_models_dir).resolve()
        else:
            models_dir = raw_models_dir.resolve()

        try:
            models_dir.mkdir(parents=True, exist_ok=True)
            os.environ["MOONSHINE_VOICE_CACHE"] = str(models_dir)
            transcriber = self._factory(self._config, models_dir)
            if self._key_terms:
                try:
                    transcriber.set_keyterms(list(self._key_terms))
                except Exception as exc:  # noqa: BLE001 - hints are optional
                    print(f"Word hints are off: {exc}", file=sys.stderr)
            if self._second_terms:
                self._second = self._load_second(models_dir)
            silence = np.zeros(_WARMUP_SAMPLES, dtype=np.float32)
            transcriber.transcribe_without_streaming(silence, _TARGET_SAMPLE_RATE)
        except STTError:
            raise
        except Exception as exc:
            raise STTError(f"Failed to load Moonshine STT: {exc}") from exc

        self._transcriber = transcriber

    def _load_second(self, models_dir: Path) -> Any:
        try:
            second = self._factory(self._config, models_dir, _SECOND_LISTEN_BOOST)
            second.set_keyterms(list(self._second_terms))
        except Exception as exc:  # noqa: BLE001 - the first listen works without it
            print(f"Second listen is off: {exc}", file=sys.stderr)
            return None
        return second

    def listen_again(
        self, audio: NDArray[np.int16], *, lead_s: float = 0.0
    ) -> TranscriptResult:
        """Transcribe again, expecting command words. Only for clips that made no sense.

        Always expecting these words made ordinary sentences worse.
        """
        lead = np.zeros(int(lead_s * _TARGET_SAMPLE_RATE), np.int16)
        clip = np.concatenate([lead, np.asarray(audio, dtype=np.int16).reshape(-1)])
        return self._transcribe_with(self._second or self._transcriber, clip)

    def close(self) -> None:
        """Free the speech models now, so Ctrl+C does not interrupt their clean-up."""
        for transcriber in {id(t): t for t in (self._transcriber, self._second)}.values():
            if transcriber is not None and hasattr(transcriber, "close"):
                transcriber.close()
        self._transcriber = self._second = None

    def transcribe(self, audio: NDArray[np.int16]) -> TranscriptResult:
        """Transcribe a full int16 mono 16 kHz clip (non-streaming)."""
        return self._transcribe_with(self._transcriber, audio)

    def _transcribe_with(
        self, transcriber: Any, audio: NDArray[np.int16]
    ) -> TranscriptResult:
        if transcriber is None:
            raise STTError("STT engine is not loaded; call load() first")

        arr = np.asarray(audio, dtype=np.int16).reshape(-1)
        if arr.size == 0:
            return TranscriptResult(text="", engine=self._config.engine, stt_ms=0.0)

        samples = int16_to_float32(np.concatenate([arr, np.zeros(_END_PAUSE, np.int16)]))
        start_ns = time.perf_counter_ns()
        transcript = transcriber.transcribe_without_streaming(
            samples, _TARGET_SAMPLE_RATE
        )
        elapsed_ns = time.perf_counter_ns() - start_ns

        lines = getattr(transcript, "lines", ()) or ()
        joined = " ".join(
            str(getattr(line, "text", "")).strip()
            for line in lines
            if str(getattr(line, "text", "")).strip()
        )
        cleaned = clean_transcript(joined)
        return TranscriptResult(
            text=cleaned,
            engine=self._config.engine,
            stt_ms=round(elapsed_ns / 1_000_000, 2),
        )


def _transcribe_file(config: Config, wav_path: Path) -> int:
    audio, sample_rate = load_wav_int16(wav_path)
    if sample_rate != _TARGET_SAMPLE_RATE:
        raise STTError(
            f"Expected {_TARGET_SAMPLE_RATE} Hz WAV, got {sample_rate} Hz"
        )
    stt = MoonshineSTT(config.stt)
    stt.load()
    result = stt.transcribe(audio)
    print(
        json.dumps(
            {
                "file": str(wav_path),
                "text": result.text,
                "engine": result.engine,
                "stt_ms": result.stt_ms,
            },
            indent=2,
        )
    )
    return 0


def _listen_once(config: Config) -> int:
    if sys.platform != "win32":
        print("Error: --listen is only supported on Windows.", file=sys.stderr)
        return 1

    stt = MoonshineSTT(config.stt)
    stt.load()
    router = RuleRouter()
    dry_config = replace(config, executor=replace(config.executor, dry_run=True))

    cancel_event = threading.Event()
    event_queue: queue.Queue[str | None] = queue.Queue()
    source = MicSource(
        sample_rate=config.audio.sample_rate,
        channels=config.audio.channels,
    )
    ptt = PushToTalk(source, config.audio, cancel_event=cancel_event)
    captured_lock = threading.Lock()
    captured: list[NDArray[np.int16]] = []
    done_event = threading.Event()
    cancelled_recording = threading.Event()

    def _on_clip(clip: NDArray[np.int16]) -> None:
        with captured_lock:
            captured.append(clip)
        done_event.set()

    def _on_cancel() -> None:
        cancelled_recording.set()

    print(
        f"Hold '{config.audio.ptt_key}' to speak, release to transcribe "
        f"(Esc to cancel, {_LISTEN_TIMEOUT_S:.0f}s timeout)...",
        flush=True,
    )

    deadline = time.monotonic() + _LISTEN_TIMEOUT_S
    with (
        PTTWorker(
            ptt,
            event_queue,
            on_clip=_on_clip,
            on_cancel=_on_cancel,
            ignore_idle_cancel=True,
        ),
        HotkeyListener(
            ptt_key=config.audio.ptt_key,
            event_queue=event_queue,
            cancel_event=cancel_event,
        ),
    ):
        while not done_event.is_set() and not cancelled_recording.is_set():
            timed_out_clip = ptt.check_timeout()
            if timed_out_clip is not None:
                _on_clip(timed_out_clip)
                break
            if time.monotonic() >= deadline:
                ptt.cancel()
                print("Timed out waiting for recording.", file=sys.stderr)
                return 1
            time.sleep(_POLL_SLEEP_S)

    if cancelled_recording.is_set():
        print("Recording cancelled.")
        return 1

    with captured_lock:
        clip = captured[0]

    transcript = stt.transcribe(clip)
    route_result = router.route(transcript.text)
    if route_result.action is None:
        output: dict[str, Any] = {
            "text": transcript.text,
            "stt_ms": transcript.stt_ms,
            "matched_rule": None,
            "action": None,
            "status": "unmatched",
            "plan": [],
        }
    else:
        exec_result = Executor(
            backend=_DryRunOnlyBackend(),
            config=dry_config,
            cancel_event=threading.Event(),
        ).execute(route_result.action)
        output = {
            "text": transcript.text,
            "stt_ms": transcript.stt_ms,
            "matched_rule": route_result.matched_rule,
            "action": route_result.action.to_dict(),
            "status": exec_result.status,
            "plan": [
                {"step": type(step).__name__, **asdict(step)}
                for step in exec_result.plan
            ],
        }
    print(json.dumps(output, indent=2))
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint for offline WAV transcription or push-to-talk dry-run routing."""
    try:
        parser = argparse.ArgumentParser(description="Ultron Moonshine STT CLI.")
        group = parser.add_mutually_exclusive_group(required=True)
        group.add_argument("--file", type=Path, help="Transcribe a mono 16 kHz WAV file.")
        group.add_argument(
            "--listen",
            action="store_true",
            help="Wait for one push-to-talk clip, transcribe, and dry-run route.",
        )
        parser.add_argument(
            "--config",
            type=Path,
            default=Path("config.toml"),
            help="Path to config.toml (default: config.toml).",
        )
        args = parser.parse_args(argv)

        cfg = load_config(args.config)
        if args.file is not None:
            return _transcribe_file(cfg, args.file)
        return _listen_once(cfg)
    except KeyboardInterrupt:
        print("Stopped.", flush=True)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
