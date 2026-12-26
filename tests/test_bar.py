import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from test_assistant import FakeKeys, FakeMic, World, _loop_config, _session
from ultron import app
from ultron.bar import LISTENING, THINKING, BarView, NoBar, view_for


class FakeBar:
    """Remembers everything it was asked to show."""

    def __init__(self) -> None:
        self.views: list[BarView | None] = []

    def show(self, view: BarView) -> None:
        self.views.append(view)

    def hide(self) -> None:
        self.views.append(None)

    def close(self) -> None: ...

    @property
    def kinds(self) -> list[str | None]:
        return [view.kind if view else None for view in self.views]


@pytest.mark.parametrize(
    ("status", "kind"),
    [("done", "done"), ("dry_run", "done"), ("ask", "question"), ("failed", "problem"),
     ("unknown", "problem"), ("declined", "done"), ("listening", "question")],
)
def test_each_status_has_a_look(status: str, kind: str) -> None:
    assert view_for(status, "text", "said").kind == kind


def test_a_question_says_how_to_answer_and_waits() -> None:
    view = view_for("ask", "Should I close Paint?", "Close Paint", answer_s=10)
    assert view.small == "“Close Paint”  say yes or no"
    assert view.stay_s == 10


def test_long_text_is_cut() -> None:
    view = view_for("done", "word " * 100, "said " * 100)
    assert len(view.main) <= 110
    assert view.main.endswith("…")
    assert len(view.small) <= 62


def _run_loop(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, script: tuple[str, ...],
    heard: str = "goodbye", mic: type = FakeMic,
) -> tuple[FakeBar, World]:
    world = World()
    session, _speaker, _shown = _session(world, heard, tmp_path)
    session.bar = bar = FakeBar()
    monkeypatch.setattr(app, "MicSource", mic)
    monkeypatch.setattr(app, "HotkeyListener", FakeKeys)
    monkeypatch.setattr(FakeKeys, "script", script)
    app.run_push_to_talk(session, _loop_config(), world.cancel)
    return bar, world


def test_order_of_one_command(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    bar, _world = _run_loop(monkeypatch, tmp_path, ("press", "release"))
    assert bar.views[1:3] == [LISTENING, THINKING]
    assert bar.kinds == ["done", "listening", "thinking", "done"]


def test_escape_never_leaves_listening_on_screen(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    worlds: list[World] = []

    class _EscAfterRelease(FakeMic):
        def stop(self) -> np.ndarray:
            worlds[0].cancel.set()
            worlds[0].clock.now += 61
            return super().stop()

    real_world = World

    def _remember(*args: object, **kwargs: object) -> World:
        worlds.append(real_world(*args, **kwargs))
        return worlds[-1]

    monkeypatch.setattr("test_bar.World", _remember)
    bar, world = _run_loop(monkeypatch, tmp_path, ("press", "release"), mic=_EscAfterRelease)
    assert bar.views[-1].main == "Cancelled."
    assert world.acted == []


def test_hands_free_shows_nothing_until_it_is_called(tmp_path: Path) -> None:
    session, _speaker, _shown = _session(World(), "private talk", tmp_path)
    session.bar = bar = FakeBar()
    session.on_clip(np.ones(16000, dtype=np.int16), ambient=True)
    assert bar.views == []
    session, _speaker, _shown = _session(World(), "My plan. Ultron, mute", tmp_path)
    session.bar = bar
    session.on_clip(np.ones(16000, dtype=np.int16), ambient=True)
    assert bar.kinds == ["done"]
    assert "plan" not in bar.views[0].small


def test_no_bar_does_nothing() -> None:
    bar = NoBar()
    bar.show(LISTENING)
    bar.hide()
    bar.close()


_WATCH_FOCUS = """
import time, win32con, win32gui
from ultron.bar import VoiceBar, view_for
bar = VoiceBar()
if not bar.wait_ready():
    raise SystemExit("no desktop")
seen, until = set(), time.monotonic() + 0.4
while time.monotonic() < until:
    seen.add(win32gui.GetForegroundWindow())
    time.sleep(0.001)
style = win32gui.GetWindowLong(bar.window, win32con.GWL_EXSTYLE)
wanted = win32con.WS_EX_NOACTIVATE | win32con.WS_EX_TRANSPARENT | win32con.WS_EX_TOOLWINDOW
window = bar.window
bar.close()
print("focus" if window in seen else "no focus",
      "safe" if style & wanted == wanted else "clickable",
      "left open" if win32gui.IsWindow(window) else "closed")
"""


@pytest.mark.skipif(sys.platform != "win32", reason="needs a Windows desktop")
def test_the_real_bar_never_takes_focus_or_clicks() -> None:
    """Each try is a new program, because only the first window of one is special."""
    for _ in range(4):
        result = subprocess.run(
            [sys.executable, "-c", _WATCH_FOCUS], capture_output=True, text=True, check=False
        )
        if "no desktop" in result.stderr:
            pytest.skip("no desktop here")
        assert result.stdout.strip() == "no focus safe closed", result.stderr
