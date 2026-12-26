import threading

import numpy as np
import pytest

from ultron.audio import PTTWorker, PushToTalk
from ultron.config import AudioConfig
from ultron.quiet import Quiet

CONFIG = AudioConfig(
    sample_rate=16000, channels=1, ptt_key="f8", min_duration_s=0.3, max_duration_s=15.0,
    beep=True, mute_while_talking=True,
)


class FakeOutput:
    """A speaker that remembers every change."""

    def __init__(self, muted: bool = False, broken: bool = False) -> None:
        self.is_muted, self.broken = muted, broken
        self.changes: list[bool] = []

    def muted(self) -> bool:
        if self.broken:
            raise OSError("no speaker")
        return self.is_muted

    def mute(self, on: bool) -> None:
        self.is_muted = on
        self.changes.append(on)

    def close(self) -> None: ...


class Mic:
    """A microphone that notes whether the PC was muted when it stopped."""

    def __init__(self, output: FakeOutput, broken: bool = False) -> None:
        self.output, self.broken = output, broken
        self.muted_at_stop: bool | None = None

    def start(self) -> None: ...

    def wait_ready(self, timeout: float) -> bool:
        return True

    def stop(self) -> np.ndarray:
        self.muted_at_stop = self.output.is_muted
        if self.broken:
            raise OSError("unplugged")
        return np.ones(16000, dtype=np.int16)


def _talk(output: FakeOutput, broken: bool = False) -> tuple[PushToTalk, Mic, list[float]]:
    now, mic = [0.0], Mic(output, broken)
    ptt = PushToTalk(
        mic, CONFIG, clock=lambda: now[0], beep_fn=lambda _hz, _ms: None,
        quiet=Quiet(lambda: output),
    )
    return ptt, mic, now


@pytest.mark.parametrize("ending", ["release", "too short", "escape", "too long"])
def test_the_sound_comes_back_however_it_ends(ending: str) -> None:
    output = FakeOutput()
    ptt, mic, now = _talk(output)
    ptt.press()
    ptt.hush()
    assert output.is_muted
    now[0] = {"too short": 0.1, "too long": 99.0}.get(ending, 1.0)
    if ending == "escape":
        ptt.cancel()
    elif ending == "too long":
        ptt.check_timeout()
    else:
        ptt.release()
    assert mic.muted_at_stop  # Quiet until the very last word.
    assert output.changes == [True, False]


def test_the_sound_comes_back_if_the_microphone_fails() -> None:
    output = FakeOutput()
    ptt, _mic, now = _talk(output, broken=True)
    ptt.press()
    ptt.hush()
    now[0] = 1.0
    with pytest.raises(OSError, match="unplugged"):
        ptt.release()
    assert not output.is_muted


def test_a_pc_the_user_muted_stays_muted() -> None:
    output = FakeOutput(muted=True)
    quiet = Quiet(lambda: output)
    quiet.hush()
    quiet.restore()
    assert output.is_muted
    assert output.changes == []


def test_no_speaker_never_stops_ultron(capsys: pytest.CaptureFixture[str]) -> None:
    quiet = Quiet(lambda: FakeOutput(broken=True))
    for _ in range(3):
        quiet.hush()
        quiet.restore()
    assert capsys.readouterr().err.count("could not be muted") == 1  # Told once.


def test_letting_go_before_the_mute_never_leaves_the_pc_silent() -> None:
    output = FakeOutput()
    ptt, _mic, now = _talk(output)
    ptt.press()
    now[0] = 1.0
    ptt.release()
    ptt.hush()
    assert output.changes == []


def test_the_worker_mutes_after_showing_that_it_listens() -> None:
    import queue

    output = FakeOutput()
    ptt, _mic, _now = _talk(output)
    shown: list[bool] = []
    done = threading.Event()
    events: queue.Queue[str | None] = queue.Queue()
    with PTTWorker(
        ptt, events, on_listening=lambda: shown.append(output.is_muted),
        on_nothing=done.set,
    ):
        events.put("press")
        events.put("release")
        assert done.wait(2)
    assert shown == [False]
    assert output.changes == [True, False]
