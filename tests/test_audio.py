import queue
import sys
import threading
import wave
from pathlib import Path

import numpy as np
import pytest
from numpy.typing import NDArray

from ultron.audio import (
    MicSource,
    PTTState,
    PTTWorker,
    PushToTalk,
    compute_audio_stats,
    main,
    save_wav,
)
from ultron.config import AudioConfig


class _FakeAudioSource:
    def __init__(self, clip: NDArray[np.int16]) -> None:
        self._clip = clip
        self.start_calls = 0
        self.stop_calls = 0
        self.events: list[str] = []

    def start(self) -> None:
        self.start_calls += 1
        self.events.append("start")

    def stop(self) -> NDArray[np.int16]:
        self.stop_calls += 1
        self.events.append("stop")
        return self._clip

    def wait_ready(self, _timeout: float) -> bool:
        self.events.append("ready")
        return True

    def discard(self) -> None:
        self.events.append("discard")


class _FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def _audio_config(*, beep: bool = False) -> AudioConfig:
    return AudioConfig(
        sample_rate=16000,
        channels=1,
        ptt_key="ctrl_r",
        min_duration_s=0.3,
        max_duration_s=15.0,
        beep=beep,
    )


def test_press_release_returns_clip_and_resets_state() -> None:
    expected = np.array([0, 1000, -1000, 500], dtype=np.int16)
    source = _FakeAudioSource(expected)
    clock = _FakeClock()
    beeps: list[tuple[int, int]] = []
    ptt = PushToTalk(
        source,
        _audio_config(beep=True),
        clock=clock,
        beep_fn=lambda hz, ms: beeps.append((hz, ms)),
    )

    assert ptt.state is PTTState.IDLE
    assert ptt.press() is True
    assert ptt.state is PTTState.RECORDING
    assert ptt.press() is False  # already recording
    clock.advance(1.2)
    clip = ptt.release()

    assert ptt.state is PTTState.IDLE
    assert clip is not None
    assert np.array_equal(clip, expected)
    assert source.start_calls == 1
    assert source.stop_calls == 1
    assert beeps == [(880, 80), (660, 80)]


def test_short_tap_is_discarded() -> None:
    source = _FakeAudioSource(np.array([10, 20, 30], dtype=np.int16))
    clock = _FakeClock()
    ptt = PushToTalk(source, _audio_config(), clock=clock)

    assert ptt.press() is True
    clock.advance(0.1)
    assert ptt.release() is None
    assert ptt.state is PTTState.IDLE
    assert source.stop_calls == 1


def test_auto_stop_at_max_duration() -> None:
    expected = np.array([123, -456, 789], dtype=np.int16)
    source = _FakeAudioSource(expected)
    clock = _FakeClock()
    ptt = PushToTalk(source, _audio_config(), clock=clock)

    assert ptt.press() is True
    clock.advance(5.0)
    assert ptt.check_timeout() is None
    assert ptt.state is PTTState.RECORDING

    clock.advance(10.0)  # total 15.0s == max_duration_s
    clip = ptt.check_timeout()
    assert clip is not None
    assert np.array_equal(clip, expected)
    assert ptt.state is PTTState.IDLE
    assert source.stop_calls == 1
    assert ptt.release() is None


def test_esc_cancel_discards_only_current_recording_and_press_recovers() -> None:
    expected = np.array([1, 2, 3, 4], dtype=np.int16)
    source = _FakeAudioSource(expected)
    clock = _FakeClock()
    cancel_event = threading.Event()
    ptt = PushToTalk(
        source,
        _audio_config(),
        clock=clock,
        cancel_event=cancel_event,
    )

    assert ptt.press() is True
    clock.advance(1.0)
    ptt.cancel()

    assert cancel_event.is_set()
    assert ptt.state is PTTState.IDLE
    assert source.stop_calls == 1
    assert ptt.release() is None

    # A subsequent press clears cancel_event and starts a fresh recording.
    assert ptt.press() is True
    assert not cancel_event.is_set()
    assert ptt.state is PTTState.RECORDING
    clock.advance(1.0)
    clip = ptt.release()
    assert clip is not None
    assert np.array_equal(clip, expected)


def test_external_cancel_event_discards_on_release() -> None:
    source = _FakeAudioSource(np.array([1, 2, 3, 4], dtype=np.int16))
    clock = _FakeClock()
    cancel_event = threading.Event()
    ptt = PushToTalk(
        source,
        _audio_config(),
        clock=clock,
        cancel_event=cancel_event,
    )

    assert ptt.press() is True
    clock.advance(1.0)
    cancel_event.set()
    assert ptt.release() is None
    assert ptt.state is PTTState.IDLE


def test_ptt_worker_processes_events_in_order() -> None:
    expected = np.array([11, 22, 33], dtype=np.int16)
    source = _FakeAudioSource(expected)
    clock = _FakeClock()

    def advancing_clock() -> float:
        clock.advance(0.5)
        return clock.now

    ptt = PushToTalk(source, _audio_config(), clock=advancing_clock)
    events: queue.Queue[str | None] = queue.Queue()
    clips: list[NDArray[np.int16]] = []
    cancels: list[str] = []

    with PTTWorker(
        ptt,
        events,
        on_clip=clips.append,
        on_cancel=lambda: cancels.append("cancelled"),
    ):
        # First recording cancelled mid-flight, then a second recording completes.
        events.put("press")
        events.put("cancel")
        events.put("press")
        events.put("release")
        events.join()

    assert source.events == ["start", "ready", "stop", "start", "ready", "stop"]
    assert cancels == ["cancelled"]
    assert len(clips) == 1
    assert np.array_equal(clips[0], expected)
    assert ptt.state is PTTState.IDLE


def test_ptt_worker_ignores_idle_cancel_when_configured() -> None:
    expected = np.array([5, 6, 7], dtype=np.int16)
    source = _FakeAudioSource(expected)
    clock = _FakeClock()

    def advancing_clock() -> float:
        clock.advance(0.5)
        return clock.now

    ptt = PushToTalk(source, _audio_config(), clock=advancing_clock)
    events: queue.Queue[str | None] = queue.Queue()
    clips: list[NDArray[np.int16]] = []
    cancels: list[str] = []

    with PTTWorker(
        ptt,
        events,
        on_clip=clips.append,
        on_cancel=lambda: cancels.append("cancelled"),
        ignore_idle_cancel=True,
    ):
        ptt.cancel_event.set()
        events.put("cancel")
        events.put("press")
        events.put("release")
        events.join()

    assert cancels == []
    assert not ptt.cancel_event.is_set()
    assert len(clips) == 1
    assert np.array_equal(clips[0], expected)


def test_save_wav_writes_valid_pcm_wave(tmp_path: Path) -> None:
    samples = np.array([0, 16384, -16384, 32767, -32768], dtype=np.int16)
    wav_path = tmp_path / "recordings" / "test.wav"
    written = save_wav(wav_path, samples, sample_rate=16000, channels=1)

    assert written == wav_path
    assert wav_path.is_file()
    with wave.open(str(wav_path), "rb") as wf:
        assert wf.getnchannels() == 1
        assert wf.getsampwidth() == 2
        assert wf.getframerate() == 16000
        assert wf.getnframes() == len(samples)
        raw_frames = wf.readframes(len(samples))
    restored = np.frombuffer(raw_frames, dtype=np.int16)
    assert np.array_equal(restored, samples)


def test_mic_source_refuses_non_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    with pytest.raises(RuntimeError, match="only supported on Windows"):
        MicSource()


def test_beep_means_the_mic_is_already_on_and_is_cut_out() -> None:
    source = _FakeAudioSource(np.array([0, 1000, -1000], dtype=np.int16))
    clock = _FakeClock()
    ptt = PushToTalk(
        source,
        _audio_config(beep=True),
        clock=clock,
        beep_fn=lambda hz, _ms: source.events.append(f"beep_{hz}"),
    )
    assert ptt.press() is True
    clock.advance(1.0)
    assert ptt.release() is not None
    assert source.events == ["start", "ready", "beep_880", "discard", "stop", "beep_660"]


def test_without_a_beep_nothing_is_thrown_away() -> None:
    source = _FakeAudioSource(np.array([1], dtype=np.int16))
    PushToTalk(source, _audio_config(), clock=_FakeClock()).press()
    assert source.events == ["start", "ready"]


def test_compute_audio_stats_reports_rms_and_clipped_pct() -> None:
    samples = np.array([0, 32767, -32768, 16384], dtype=np.int16)
    stats = compute_audio_stats(samples, 16000)
    assert stats["duration_s"] == pytest.approx(4 / 16000)
    assert stats["peak"] == 32768
    assert stats["clipped_pct"] == pytest.approx(50.0)
    assert stats["rms"] > 0.5


def test_cli_keyboard_interrupt_prints_stopped(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def raise_interrupt(_path: Path) -> object:
        raise KeyboardInterrupt

    monkeypatch.setattr("ultron.audio.load_config", raise_interrupt)
    assert main(["--record"]) == 130
    assert capsys.readouterr().out.strip() == "Stopped."


def test_cli_record_refuses_non_windows(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    repo_config = Path(__file__).resolve().parents[1] / "config.toml"
    exit_code = main(["--config", str(repo_config), "--record"])
    assert exit_code == 1
    assert "only supported on Windows" in capsys.readouterr().err


def test_ptt_worker_survives_a_microphone_error() -> None:
    """A mic unplugged once must not leave the assistant deaf for good."""

    class _BrokenOnce:
        def __init__(self) -> None:
            self.starts = 0

        def start(self) -> None:
            self.starts += 1
            if self.starts == 1:
                raise RuntimeError("no microphone")

        def stop(self) -> np.ndarray:
            return np.ones(16000, dtype=np.int16)

        def wait_ready(self, _timeout: float) -> bool:
            return True

        def discard(self) -> None: ...

    now = [0.0]
    events: queue.Queue[str | None] = queue.Queue()
    clips: list[np.ndarray] = []
    errors: list[Exception] = []
    ptt = PushToTalk(_BrokenOnce(), _audio_config(), clock=lambda: now[0])
    with PTTWorker(ptt, events, on_clip=clips.append, on_error=errors.append):
        for event in ("press", "release", "press"):
            events.put(event)
        events.join()
        now[0] = 1.0
        events.put("release")
        events.join()
    assert [str(exc) for exc in errors] == ["no microphone"]
    assert len(clips) == 1


class _FakeDevice:
    """Stands in for sounddevice and counts how often the microphone is set up."""

    def __init__(self) -> None:
        self.opened = 0
        self.unplugged = False

    def InputStream(self, **options: object) -> "_FakeDevice":
        self.opened += 1
        self.unplugged = False
        self.callback = options["callback"]
        return self

    def start(self) -> None:
        if self.unplugged:
            raise RuntimeError("device gone")
        self.callback(np.array([[5], [6]], dtype=np.int16), 2, None, None)

    def stop(self) -> None: ...

    def close(self) -> None: ...


def test_microphone_is_set_up_once_and_again_after_unplugging(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    device = _FakeDevice()
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setitem(sys.modules, "sounddevice", device)
    waits: list[float] = []
    monkeypatch.setattr("ultron.audio.time.sleep", waits.append)
    mic = MicSource()
    mic.prepare()
    assert mic.stop().size == 0  # Set up, but nothing recorded yet.
    for _ in range(3):
        mic.start()
        assert mic.wait_ready(0)
        assert mic.stop().tolist() == [5, 6]
    assert device.opened == 1
    assert waits == [0.2] * 3  # Keeps listening briefly after the key is released.
    device.unplugged = True
    mic.start()
    assert mic.stop().tolist() == [5, 6]
    assert device.opened == 2
