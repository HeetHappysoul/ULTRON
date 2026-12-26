import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from test_assistant import FakeKeys, FakeMic, World, _loop_config, _session
from ultron import app
from ultron.actions import Action, ActionType
from ultron.bar import LISTENING, THINKING, BarView, NoBar, view_for, working_on
from ultron.paint import BarPicture, EdgePicture, Spot, VoiceTrail, Words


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
    assert view.small == "Yes or no?"
    assert view.stay_s == 10


def test_long_text_is_cut() -> None:
    view = view_for("failed", "word " * 100, "said " * 100)
    assert len(view.main) <= 110
    assert view.main.endswith("…")
    assert len(view.small) <= 62


def test_what_was_heard_is_shown_only_if_it_went_wrong() -> None:
    assert view_for("done", "Notepad is open.", "open notepad").small == ""
    assert view_for("unknown", "Sorry.", "open note bad").small == "“open note bad”"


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


def _picture(**moving: Spot) -> BarPicture:
    words = [Words(np.ones((20, 120), dtype=np.float32), 160, 11, 0.95)]
    return BarPicture(300, 42, 1.0, words, **moving)


def _trail(level: float, frames: int = 60) -> VoiceTrail:
    trail = VoiceTrail()
    for _ in range(frames):
        trail.step(1 / 30, level)
    return trail


_TRAIL, _DOTS = Spot(80, 21, 118, 22), Spot(35, 21, 30, 12)


@pytest.mark.parametrize("moving", [{}, {"trail": _TRAIL}, {"dots": _DOTS}])
def test_every_frame_is_black_and_white_and_valid(moving: dict[str, Spot]) -> None:
    """Colours may never be stronger than alpha, or Windows shows garbage."""
    picture = _picture(**moving)
    for now in (0.0, 0.7, 12345.6):
        frame = picture.frame(now, _trail(1.0), left=0.5)
        assert frame.shape == (picture.size[1], picture.size[0], 4)
        assert (frame[..., 0] <= frame[..., 3]).all()
        assert (frame[..., 0] == frame[..., 1]).all() and (frame[..., 1] == frame[..., 2]).all()
        assert frame[0, 0, 3] <= 8  # The shadow fades out before the window ends.


def test_the_line_follows_the_voice() -> None:
    picture = _picture(trail=_TRAIL)
    quiet, loud = (picture.frame(0.0, _trail(level)).astype(int).sum() for level in (0.0, 1.0))
    assert loud > quiet


def test_the_newest_sound_is_on_the_right_and_travels_left() -> None:
    trail = _trail(0.0)
    trail.step(0.06, 1.0)
    trail.step(0.06, 0.0)
    where = list(trail.levels).index(1.0)
    assert where >= trail.COUNT - 1
    for _ in range(10):
        trail.step(0.06, 0.0)
    assert list(trail.levels).index(1.0) < where
    trail.reset()
    assert max(trail.levels) == 0  # The last command is not shown again.


def test_screen_edge_is_a_dark_frame_that_leaves_the_middle_free() -> None:
    edge = EdgePicture(640, 360, 1.0)
    dark = np.zeros((360, 640), dtype=int)
    covered = np.zeros((360, 640), dtype=int)
    for name, (x, y, width, height) in edge.places.items():
        picture = edge.pictures[name]
        assert picture.shape == (height, width, 4)
        assert (picture[..., 0] <= picture[..., 3]).all()
        dark[y : y + height, x : x + width] = picture[..., 3]
        covered[y : y + height, x : x + width] += 1
    assert covered.max() == 1  # Strips never overlap.
    assert (dark[0] == 255).all() and (dark[:, -1] == 255).all()
    assert (np.diff(dark[180, 8:90]) <= 0).all()  # Softer towards the middle.
    assert not dark[100:260, 100:540].any()
    assert (np.abs(np.diff(dark[:, 320])) < 128).sum() > 350  # No hard step between strips.


_WATCH_FOCUS = """
import time, win32con, win32gui
from ultron.bar import VoiceBar, view_for, working_on
bar = VoiceBar()
if not bar.wait_ready():
    broken = isinstance(bar.error, (AttributeError, NameError, TypeError, ValueError))
    raise SystemExit(f"bug: {bar.error!r}" if broken else "no desktop")
seen, until = set(), time.monotonic() + 0.5
bar.show(working_on("open Notepad"))
bar.numbers([(1, 300, 300), (2, 500, 400)])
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
      "all" if up == [True] * 6 else f"shown {up}",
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
        assert result.stdout.strip() == "no focus safe all gone closed", result.stderr
