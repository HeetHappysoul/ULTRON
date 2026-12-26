import argparse
import queue
import sys
import threading
import time
import wave
from collections.abc import Callable, Sequence
from enum import StrEnum
from pathlib import Path
from typing import Any, Protocol, Self

import numpy as np
from numpy.typing import NDArray

from ultron.config import AudioConfig, Config, load_config
from ultron.hotkeys import HotkeyListener
from ultron.quiet import Quiet

_START_BEEP_HZ = 880
_STOP_BEEP_HZ = 660
_BEEP_DURATION_MS = 80
_BEEP_WAIT_S = 0.3
_RECORD_TIMEOUT_S = 30.0
_POLL_SLEEP_S = 0.02
_MIC_READY_S = 1.0
_TAIL_S = 0.2  # People let go of the key while still finishing the last word.


class PTTState(StrEnum):
    """Push-to-talk recorder states."""

    IDLE = "idle"
    RECORDING = "recording"


class AudioSource(Protocol):
    """Abstract audio capture source returning int16 PCM samples."""

    def start(self) -> None: ...

    def stop(self) -> NDArray[np.int16]: ...

    def wait_ready(self, timeout: float) -> bool: ...


def _play_beep(freq_hz: int, duration_ms: int) -> threading.Thread | None:
    if sys.platform != "win32":
        return None

    def _beep() -> None:
        try:
            import winsound

            winsound.Beep(freq_hz, duration_ms)
        except (RuntimeError, OSError):
            pass

    thread = threading.Thread(target=_beep, daemon=True)
    thread.start()
    return thread


class MicSource:
    """Windows microphone capture using sounddevice InputStream (lazy-imported)."""

    def __init__(self, sample_rate: int = 16000, channels: int = 1) -> None:
        if sys.platform != "win32":
            raise RuntimeError("MicSource is only supported on Windows")
        import sounddevice as sd

        self._sd = sd
        self._sample_rate = sample_rate
        self._channels = channels
        self._lock = threading.Lock()
        self._frames: list[NDArray[np.int16]] = []
        self._stream: Any = None
        self._ready = threading.Event()
        self._recording = False
        self.latest: NDArray[np.int16] = np.empty(0, dtype=np.int16)

    def _callback(
        self,
        indata: NDArray[np.int16],
        _frames: int,
        _time_info: Any,
        _status: Any,
    ) -> None:
        chunk = np.asarray(indata, dtype=np.int16).reshape(-1).copy()
        with self._lock:
            self._frames.append(chunk)
        self.latest = chunk
        self._ready.set()

    def wait_ready(self, timeout: float) -> bool:
        """Wait until sound is really arriving, not just until the mic was asked for."""
        return self._ready.wait(timeout)

    def prepare(self) -> None:
        """Set the microphone up without recording.

        Setting it up on every key press took 0.4 to 0.6 seconds in the first live test.
        Nothing is captured until start() is called.
        """
        if self._stream is None:
            self._stream = self._sd.InputStream(
                samplerate=self._sample_rate,
                channels=self._channels,
                dtype="int16",
                callback=self._callback,
            )

    def start(self) -> None:
        """Start recording, setting the microphone up again if it has changed."""
        if self._recording:
            return
        self._ready.clear()
        with self._lock:
            self._frames.clear()
        self.prepare()
        try:
            self._stream.start()
        except Exception:  # noqa: BLE001 - e.g. a headset was unplugged since last time
            self.close()
            self.prepare()
            self._stream.start()
        self._recording = True

    def stop(self) -> NDArray[np.int16]:
        """Stop recording and return the int16 samples. The microphone stays set up."""
        if self._recording:
            time.sleep(_TAIL_S)
            self._recording = False
            try:
                self._stream.stop()
            except Exception:  # noqa: BLE001 - set it up afresh next time
                self.close()
        with self._lock:
            if not self._frames:
                return np.empty(0, dtype=np.int16)
            collected = np.concatenate(self._frames)
            self._frames.clear()
            return collected.astype(np.int16, copy=False)

    def close(self) -> None:
        """Let go of the microphone."""
        stream = self._stream
        self._stream = None
        self._recording = False
        if stream is not None:
            try:
                stream.close()
            except Exception as exc:  # noqa: BLE001 - it may already be gone
                print(f"Microphone did not close cleanly: {exc}", file=sys.stderr)


class PushToTalk:
    """Thread-safe IDLE -> RECORDING -> IDLE push-to-talk controller."""

    def __init__(
        self,
        source: AudioSource,
        config: AudioConfig | Config,
        clock: Callable[[], float] = time.monotonic,
        cancel_event: threading.Event | None = None,
        beep_fn: Callable[[int, int], None] | None = None,
        quiet: Quiet | None = None,
    ) -> None:
        """quiet: mutes the PC while the key is held. None leaves the sound alone."""
        self._quiet = quiet
        self._beep: threading.Thread | None = None
        self._source = source
        self._config = config.audio if isinstance(config, Config) else config
        self._clock = clock
        self.cancel_event = (
            cancel_event if cancel_event is not None else threading.Event()
        )
        self._beep_fn = beep_fn
        self._lock = threading.Lock()
        self._state = PTTState.IDLE
        self._started_at: float | None = None
        self.mic_ms = 0.0  # How long the microphone took to open last time.

    @property
    def state(self) -> PTTState:
        """Current state of the push-to-talk controller."""
        with self._lock:
            return self._state

    def _emit_beep(self, freq_hz: int) -> None:
        if not self._config.beep:
            return
        if self._beep_fn is not None:
            self._beep_fn(freq_hz, _BEEP_DURATION_MS)
        else:
            self._beep = _play_beep(freq_hz, _BEEP_DURATION_MS)

    def press(self) -> bool:
        """Start recording if IDLE. The beep means the microphone is already on.

        The beep plays while Ultron already listens, and stays in the recording. Cutting
        it out also cut the first word of anyone who spoke at once: 23 of 30 real
        commands were understood then, and 29 or 30 with the beep left in.
        """
        with self._lock:
            if self._state is PTTState.RECORDING:
                return False
            self.cancel_event.clear()
            asked_at = self._clock()
            self._source.start()
            self._source.wait_ready(_MIC_READY_S)
            self.mic_ms = (self._clock() - asked_at) * 1000
            self._emit_beep(_START_BEEP_HZ)
            self._started_at = self._clock()
            self._state = PTTState.RECORDING
        return True

    def hush(self) -> None:
        """Mute the PC's sound, once the beep has been heard."""
        if self._quiet is None:
            return
        if self._beep is not None:
            self._beep.join(_BEEP_WAIT_S)
        with self._lock:
            if self._state is PTTState.RECORDING:
                self._quiet.hush()

    def _stop_source(self) -> NDArray[np.int16]:
        """Stop recording. The sound comes back even if the microphone fails."""
        try:
            return self._source.stop()
        finally:
            self._state = PTTState.IDLE
            self._started_at = None
            if self._quiet is not None:
                self._quiet.restore()

    def release(self) -> NDArray[np.int16] | None:
        """Stop recording and return clip, or None if cancelled or too short."""
        with self._lock:
            if self._state is not PTTState.RECORDING:
                return None
            started_at = (
                self._started_at if self._started_at is not None else self._clock()
            )
            duration = self._clock() - started_at
            clip = self._stop_source()

        self._emit_beep(_STOP_BEEP_HZ)

        if self.cancel_event.is_set():
            return None
        if duration < self._config.min_duration_s:
            return None
        return clip

    def check_timeout(self) -> NDArray[np.int16] | None:
        """Auto-stop if max_duration_s elapsed, or discard if Esc/cancelled."""
        with self._lock:
            if self._state is not PTTState.RECORDING:
                return None
            started_at = (
                self._started_at if self._started_at is not None else self._clock()
            )
            elapsed = self._clock() - started_at
            cancelled = self.cancel_event.is_set()
            if not cancelled and elapsed < self._config.max_duration_s:
                return None
            clip = self._stop_source()

        self._emit_beep(_STOP_BEEP_HZ)
        if cancelled:
            return None
        return clip

    def cancel(self) -> None:
        """Set cancel_event and discard any recording in progress."""
        self.cancel_event.set()
        stopped = False
        with self._lock:
            if self._state is PTTState.RECORDING:
                self._stop_source()
                stopped = True
        if stopped:
            self._emit_beep(_STOP_BEEP_HZ)


class PTTWorker:
    """Worker thread consuming press/release/cancel events from a queue in order."""

    def __init__(
        self,
        ptt: PushToTalk,
        event_queue: queue.Queue[str | None],
        on_clip: Callable[[NDArray[np.int16]], None] | None = None,
        on_cancel: Callable[[], None] | None = None,
        ignore_idle_cancel: bool = False,
        on_press: Callable[[], None] | None = None,
        on_error: Callable[[Exception], None] | None = None,
        on_listening: Callable[[], None] | None = None,
        on_nothing: Callable[[], None] | None = None,
    ) -> None:
        self._on_listening = on_listening
        self._on_nothing = on_nothing
        self._on_press = on_press
        self._on_error = on_error
        self._ptt = ptt
        self._queue = event_queue
        self._on_clip = on_clip
        self._on_cancel = on_cancel
        self._ignore_idle_cancel = ignore_idle_cancel
        self._thread: threading.Thread | None = None

    def _handle_event(self, event: str) -> None:
        if event == "press":
            if self._on_press is not None:
                self._on_press()
            if self._ptt.press():
                if self._on_listening is not None:
                    self._on_listening()
                self._ptt.hush()
            return
        if event == "release":
            was_recording = self._ptt.state is PTTState.RECORDING
            clip = self._ptt.release()
            if clip is not None and self._on_clip is not None:
                self._on_clip(clip)
            elif clip is None and was_recording and self._on_nothing is not None:
                self._on_nothing()
            return
        if event == "cancel":
            was_recording = self._ptt.state is PTTState.RECORDING
            if self._ignore_idle_cancel and not was_recording:
                self._ptt.cancel_event.clear()
                return
            self._ptt.cancel()
            if was_recording and self._on_cancel is not None:
                self._on_cancel()

    def _run(self) -> None:
        while True:
            event = self._queue.get()
            try:
                if event is None:
                    return
                self._handle_event(event)
            except Exception as exc:  # noqa: BLE001 - one mic error must not end the thread
                if self._on_error is not None:
                    self._on_error(exc)
                else:
                    print(f"Microphone error: {exc}", file=sys.stderr)
            finally:
                self._queue.task_done()

    def start(self) -> None:
        """Start the worker thread if not already running."""
        if self._thread is not None:
            return
        thread = threading.Thread(target=self._run, daemon=True)
        thread.start()
        self._thread = thread

    def stop(self, timeout: float = 2.0) -> None:
        """Signal the worker thread to stop and wait for it to finish."""
        thread = self._thread
        self._thread = None
        if thread is None:
            return
        self._queue.put(None)
        thread.join(timeout=timeout)

    def __enter__(self) -> Self:
        self.start()
        return self

    def __exit__(self, *_exc: object) -> None:
        self.stop()


def compute_audio_stats(
    clip: NDArray[np.int16],
    sample_rate: int,
) -> dict[str, float | int]:
    """Compute duration, peak, RMS, and clipped sample percentage for int16 PCM."""
    duration_s = len(clip) / sample_rate if sample_rate > 0 else 0.0
    if clip.size == 0:
        return {
            "duration_s": 0.0,
            "peak": 0,
            "peak_norm": 0.0,
            "rms": 0.0,
            "clipped_pct": 0.0,
        }
    samples_i32 = clip.astype(np.int32)
    abs_samples = np.abs(samples_i32)
    peak_i16 = int(np.max(abs_samples))
    peak_norm = peak_i16 / 32768.0
    norm = samples_i32.astype(np.float64) / 32768.0
    rms = float(np.sqrt(np.mean(norm * norm)))
    clipped_pct = 100.0 * float(np.sum(abs_samples >= 32767)) / float(clip.size)
    return {
        "duration_s": duration_s,
        "peak": peak_i16,
        "peak_norm": peak_norm,
        "rms": rms,
        "clipped_pct": clipped_pct,
    }


def save_wav(
    path: Path,
    audio: NDArray[np.int16],
    sample_rate: int = 16000,
    channels: int = 1,
) -> Path:
    """Write int16 PCM audio samples to a WAV file using stdlib wave."""
    out_path = Path(path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    pcm = np.asarray(audio, dtype=np.int16)
    with wave.open(str(out_path), "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm.tobytes())
    return out_path


def _record_once(config: Config, output_path: Path) -> int:
    if sys.platform != "win32":
        print("Error: --record is only supported on Windows.", file=sys.stderr)
        return 1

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
        f"Hold '{config.audio.ptt_key}' to record, release to save "
        f"(Esc to cancel recording, {_RECORD_TIMEOUT_S:.0f}s timeout)...",
        flush=True,
    )

    deadline = time.monotonic() + _RECORD_TIMEOUT_S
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

    save_wav(
        output_path,
        clip,
        sample_rate=config.audio.sample_rate,
        channels=config.audio.channels,
    )
    stats = compute_audio_stats(clip, config.audio.sample_rate)
    print(
        f"Saved {output_path}: duration={stats['duration_s']:.2f}s, "
        f"peak={stats['peak']} ({stats['peak_norm']:.3f}), "
        f"rms={stats['rms']:.4f}, clipped_pct={stats['clipped_pct']:.2f}%"
    )
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint for push-to-talk audio recording."""
    try:
        parser = argparse.ArgumentParser(description="Ultron push-to-talk audio CLI.")
        parser.add_argument(
            "--record",
            action="store_true",
            help="Wait for one push-to-talk recording and save recordings/test.wav.",
        )
        parser.add_argument(
            "--config",
            type=Path,
            default=Path("config.toml"),
            help="Path to config.toml (default: config.toml).",
        )
        parser.add_argument(
            "--output",
            type=Path,
            default=Path("recordings/test.wav"),
            help="Output WAV path (default: recordings/test.wav).",
        )
        args = parser.parse_args(argv)

        if not args.record:
            parser.print_help()
            return 0

        cfg = load_config(args.config)
        return _record_once(cfg, args.output)
    except KeyboardInterrupt:
        print("Stopped.", flush=True)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
