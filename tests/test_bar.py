import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from test_assistant import FakeKeys, FakeMic, World, _loop_config, _session
from ultron import app
from ultron.actions import Action, ActionType
from ultron.bar import LISTENING, THINKING, BarView, NoBar, view_for, working_on
from ultron.paint import MOODS, BarPicture, EdgePicture, VoiceBars, Words


class FakeBar:
    """Remembers everything it was asked to show."""

    def __init__(self) -> None:
        self.views: list[BarView | None] = []

    def show(self, view: BarView) -> None:
        self.views.append(view)

    def hide(self) -> None:
        self.views.append(None)

    def vanish(self, seconds: float) -> None:
        self.views.append(BarView("vanished", "", "", seconds))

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
    bar.vanish(1)
    bar.close()


def test_control_is_shown_with_what_is_being_done() -> None:
    bar = FakeBar()
    app.show_control(bar, Action(ActionType.OPEN_APP, {"app": "notepad"}))
    assert bar.views == [working_on("open Notepad")]
    assert bar.views[0].main == "Open Notepad"
    assert bar.views[0].stay_s is None  # It stays for as long as the work takes.


def test_a_screenshot_never_shows_ultron_itself() -> None:
    bar = FakeBar()
    app.show_control(bar, Action(ActionType.SCREENSHOT, {}))
    assert bar.kinds == ["vanished"]


def _picture(scale: float = 1.0) -> BarPicture:
    ink = np.ones((20, 120), dtype=np.float32)
    words = [Words(ink, 62, 20, 0.95, shimmer=True)]
    return BarPicture(300, 62, scale, words, MOODS["thinking"].colours)


@pytest.mark.parametrize("kind", sorted(MOODS))
def test_every_frame_is_a_picture_windows_accepts(kind: str) -> None:
    """Colours may never be stronger than alpha, or Windows shows garbage."""
    picture = _picture()
    for now in (0.0, 0.7, 12345.6):
        frame = picture.frame(now, MOODS[kind], 1.0, [1.0] * 5, left=0.5)
        assert frame.shape == (picture.size[1], picture.size[0], 4)
        assert (frame[..., :3].max(axis=2).astype(int) <= frame[..., 3].astype(int) + 1).all()
        assert frame[0, 0, 3] <= 12  # The light fades out before the window ends.


def test_the_light_moves_and_follows_the_voice() -> None:
    picture, mood = _picture(), MOODS["listening"]
    quiet = picture.frame(1.0, mood, 0.0, [0.2] * 5)
    assert (quiet != picture.frame(1.5, mood, 0.0, [0.2] * 5)).any()
    loud = picture.frame(1.0, mood, 1.0, [0.2] * 5)
    assert loud.astype(int).sum() > quiet.astype(int).sum()


def test_voice_bars_rise_faster_than_they_fall() -> None:
    bars = VoiceBars()
    before = bars.heights[2]
    for frame in range(6):
        bars.step(frame / 30, 1 / 30, "listening", 1.0)
    top = bars.heights[2]
    assert top > before + 0.15
    bars.step(0.2, 1 / 30, "listening", 0.0)
    assert bars.heights[2] > top * 0.6


def test_screen_edge_covers_the_border_and_leaves_the_middle_free() -> None:
    edge = EdgePicture(640, 360, 1.0)
    covered = np.zeros((360, 640), dtype=int)
    for name, (x, y, width, height) in edge.places.items():
        frame = edge.frame(name, 3.0, MOODS["working"], 1.0)
        assert frame.shape == (height, width, 4)
        covered[y : y + height, x : x + width] += 1
    assert covered.max() == 1  # Strips never overlap.
    assert covered[0].all() and covered[-1].all() and covered[:, 0].all()
    assert not covered[28:-28, 28:-28].any()


_WATCH_FOCUS = """
import time, win32con, win32gui
from ultron.bar import VoiceBar, view_for, working_on
bar = VoiceBar()
if not bar.wait_ready():
    raise SystemExit("no desktop")
seen, until = set(), time.monotonic() + 0.5
bar.show(working_on("open Notepad"))
while time.monotonic() < until:
    seen.add(win32gui.GetForegroundWindow())
    time.sleep(0.001)
wanted = (win32con.WS_EX_NOACTIVATE | win32con.WS_EX_TRANSPARENT | win32con.WS_EX_TOOLWINDOW
          | win32con.WS_EX_LAYERED | win32con.WS_EX_TOPMOST)
windows = bar.windows
styles = [win32gui.GetWindowLong(w, win32con.GWL_EXSTYLE) & wanted == wanted for w in windows]
up = [bool(win32gui.IsWindowVisible(w)) for w in windows]
bar.vanish(5)
gone = [not win32gui.IsWindowVisible(w) for w in windows]
error = bar.error
bar.close()
print("focus" if set(windows) & seen else "no focus",
      "safe" if all(styles) else "clickable",
      "five" if up == [True] * 5 else f"shown {up}",
      "gone" if all(gone) else "in the screenshot",
      "left open" if any(map(win32gui.IsWindow, windows)) else "closed", error or "")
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
        assert result.stdout.strip() == "no focus safe five gone closed", result.stderr
