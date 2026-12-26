"""A small bar at the bottom of the screen: listening, what was heard, what was done.

It must never take the keyboard focus. If it did, "type hello" would type into the bar.
So the window cannot be activated, clicks pass through it, and it holds no controls.
"""

import queue
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from ultron.paint import MOODS, BarPicture, EdgePicture, VoiceBars, Words

_SHOW_S = 4.0  # How long a finished reply stays up.
_MAX_SAID = 60
_MAX_REPLY = 110


@dataclass(frozen=True)
class BarView:
    """Everything the bar shows at one moment."""

    kind: str  # listening, thinking, working, done, question or problem
    main: str
    small: str = ""
    stay_s: float | None = _SHOW_S  # None means until something else happens.


LISTENING = BarView("listening", "Speak, then let go", "Listening", None)
THINKING = BarView("thinking", "One moment", "", None)
_PROBLEMS = frozenset(
    {
        "failed",
        "unknown",
        "unknown_name",
        "unclear_time",
        "which",
        "close_site",
        "empty",
    }
)


def working_on(task: str) -> BarView:
    """Shown while Ultron controls the PC. The screen edge glows too."""
    task = _shorten(task, _MAX_REPLY)
    return BarView("working", task[:1].upper() + task[1:], "Working. Esc stops", None)


def _shorten(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def view_for(
    status: str, reply: str, said: str = "", *, answer_s: float = 10.0
) -> BarView:
    """Choose what to show for one reply."""
    small = f"“{_shorten(said, _MAX_SAID)}”" if said else ""
    main = _shorten(reply, _MAX_REPLY)
    if status == "ask":
        hint = "say yes or no"
        return BarView(
            "question", main, f"{small}  {hint}" if small else hint, answer_s
        )
    if status == "listening":
        return BarView("question", main, "Say a command", answer_s)
    if status in _PROBLEMS:
        return BarView("problem", main, small, _SHOW_S + 1)
    return BarView("done", main, small)


class Bar(Protocol):
    """Shows what Ultron is doing."""

    def show(self, view: BarView) -> None: ...

    def hide(self) -> None: ...

    def vanish(self, seconds: float) -> None: ...

    def close(self) -> None: ...


class NoBar:
    """Used when the bar is off. Everything is still printed."""

    def show(self, view: BarView) -> None:
        """Do nothing."""

    def hide(self) -> None:
        """Do nothing."""

    def vanish(self, seconds: float) -> None:
        """Do nothing."""

    def close(self) -> None:
        """Do nothing."""


_MAX_WIDTH = 520
_MIN_WIDTH = 250
_LEFT = 62  # Room for the moving voice bars.
_PAD = 20
_ROW_GAP = 3
_GAP = 22  # Distance from the taskbar.
_FRAME_S = 1 / 30
_IDLE_S = 0.25
_RISE = 12  # The bar slides up this far as it appears.
_EDGE_MIN_S = 1.4  # Most commands take 0.2 s, too short to notice.
_EDGE_FADE_S = 0.5


class VoiceBar:
    """The real bar and the glowing screen edge, drawn on their own thread.

    A window belongs to the thread that made it, so other threads just leave a message,
    and the drawing thread picks it up.
    """

    def __init__(
        self, *, badge: str = "", level: Callable[[], float] | None = None
    ) -> None:
        self._badge = badge
        self.level = level or (lambda: 0.0)
        self._messages: queue.Queue[_Message] = queue.Queue()
        self._ready = threading.Event()
        self.error: Exception | None = None
        self.windows: tuple[int, ...] = ()  # The bar first, then the four edges.
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def wait_ready(self, timeout: float = 5.0) -> bool:
        """Wait for the window. False means Ultron runs without a bar."""
        return self._ready.wait(timeout) and self.error is None

    def show(self, view: BarView) -> None:
        """Show something new."""
        self._messages.put(view)

    def hide(self) -> None:
        """Clear the bar."""
        self._messages.put(None)

    def vanish(self, seconds: float) -> None:
        """Be gone at once, and stay away for a moment, so a screenshot is clean."""
        gone = threading.Event()
        self._messages.put(_Vanish(seconds, gone))
        gone.wait(0.5)

    def close(self) -> None:
        """Remove the bar."""
        self._messages.put(_Close())
        self._thread.join(3)

    def _run(self) -> None:
        try:
            drawing = _Drawing(self._badge, lambda: self.level(), self._messages)
        except Exception as exc:  # noqa: BLE001 - Ultron must work without a bar
            self.error = exc
            self._ready.set()
            return
        self.windows = drawing.windows
        self._ready.set()
        try:
            drawing.run()
        except Exception as exc:  # noqa: BLE001 - Ultron must work without a bar
            self.error = exc
        finally:
            drawing.close()


@dataclass(frozen=True)
class _Vanish:
    seconds: float
    gone: threading.Event


@dataclass(frozen=True)
class _Close:
    pass


_Message = BarView | _Vanish | _Close | None


class _Drawing:
    """Owns every window. Lives and dies on the drawing thread."""

    def __init__(
        self,
        badge: str,
        level: Callable[[], float],
        messages: "queue.Queue[_Message]",
    ) -> None:
        from ultron import overlay

        self._system = overlay
        self._badge, self._level, self._messages = badge, level, messages
        overlay.use_real_pixels()
        scale = self._scale = overlay.screen_scale()
        self._bar = overlay.Overlay()
        self._edge = EdgePicture(*overlay.screen_size(), scale)
        self._strips = {name: overlay.Overlay() for name in self._edge.places}
        self.windows = (self._bar.window, *(s.window for s in self._strips.values()))
        self._big = overlay.Lettering(round(15.5 * scale), 400)
        self._little = overlay.Lettering(round(12.5 * scale), 600)
        self._moves = overlay.animations_on()
        self._stripes = VoiceBars()
        self._picture: BarPicture | None = None
        self._view: BarView | None = None
        self._until: float | None = None
        self._away_until = 0.0
        self._edge_until = 0.0
        self._bar_alpha = self._edge_alpha = 0.0
        self._kind = "done"
        self._last = time.monotonic()

    def _px(self, size: float) -> int:
        return round(size * self._scale)

    def close(self) -> None:
        for window in (self._bar, *self._strips.values()):
            window.close()
        self._big.close()
        self._little.close()

    def run(self) -> None:
        """Draw until told to stop. Costs nothing while there is nothing to show."""
        while True:
            busy = self._view is not None or self._bar_alpha > 0 or self._edge_alpha > 0
            due = self._last + _FRAME_S - time.monotonic()
            try:
                message = self._messages.get(timeout=max(0.001, due) if busy else _IDLE_S)
                while True:
                    if isinstance(message, _Close):
                        return
                    self._take(message)
                    message = self._messages.get_nowait()
            except queue.Empty:
                pass
            now = time.monotonic()
            passed = min(0.1, now - self._last)
            self._last = now
            if self._until is not None and now >= self._until:
                self._change(None, now)
            self._system.handle_messages()
            if now >= self._away_until:
                self._draw_bar(now, passed)
                self._draw_edge(now, passed)

    def _take(self, message: "BarView | _Vanish | None") -> None:
        now = time.monotonic()
        if not isinstance(message, _Vanish):
            self._change(message, now)
            return
        self._view, self._until = None, None
        self._bar_alpha = self._edge_alpha = 0.0
        self._edge_until = 0.0
        self._away_until = now + message.seconds
        for window in (self._bar, *self._strips.values()):
            window.hide()
        message.gone.set()

    def _change(self, view: BarView | None, now: float) -> None:
        self._view = view
        stay = view.stay_s if view is not None else None
        self._until = None if stay is None else max(now, self._away_until) + stay
        if view is None:
            return
        if view.kind == "working":
            self._edge_until = now + _EDGE_MIN_S
        self._picture = self._prepare(view)
        if self._bar.shown:
            self._bar.raise_up()

    def _prepare(self, view: BarView) -> BarPicture:
        """Lay out the words. The bar is as wide as they need."""
        px = self._px
        badge = self._little.draw(self._badge, px(200)) if self._badge else None
        side = badge.shape[1] + px(18) if badge is not None else 0
        room = px(_MAX_WIDTH - _LEFT - _PAD) - side
        small = self._little.draw(view.small, room) if view.small else None
        main = self._big.draw(view.main, room)
        rows = [ink for ink in (small, main) if ink is not None]
        text_w = max(ink.shape[1] for ink in rows)
        text_h = sum(ink.shape[0] for ink in rows) + px(_ROW_GAP) * (len(rows) - 1)
        width = max(px(_MIN_WIDTH), px(_LEFT + _PAD) + text_w + side)
        height = max(px(62), text_h + px(24))
        top = (height - text_h) // 2
        words = []
        if small is not None:
            words.append(Words(small, px(_LEFT), top, 0.55))
            top += small.shape[0] + px(_ROW_GAP)
        shines = self._moves and view.kind in ("thinking", "working")
        words.append(Words(main, px(_LEFT), top, 0.95, shimmer=shines))
        if badge is not None:
            left = width - px(_PAD) - badge.shape[1]
            words.append(Words(badge, left, (height - badge.shape[0]) // 2, 0.45))
        accent = MOODS[view.kind].colours
        return BarPicture(width, height, self._scale, words, accent)

    def _draw_bar(self, now: float, passed: float) -> None:
        shown = self._view is not None
        # Appear fast, because it answers a key press. Leave gently.
        self._bar_alpha += passed / 0.12 if shown else -passed / 0.2
        self._bar_alpha = min(1.0, max(0.0, self._bar_alpha))
        if self._picture is None or self._bar_alpha <= 0:
            self._bar.hide()
            return
        view = self._view
        if view is not None:
            self._kind = view.kind
        level = min(1.0, self._level() * 6) if self._kind == "listening" else 0.0
        clock = now if self._moves else 0.0
        heights = self._stripes.step(clock, passed, self._kind, level)
        left = 0.0
        if view is not None and view.kind == "question" and view.stay_s and self._until:
            left = (self._until - now) / view.stay_s
        pixels = self._picture.frame(clock, MOODS[self._kind], level, heights, left)
        area_left, _top, area_right, area_bottom = self._system.work_area()
        width, height = self._picture.size
        ease = 1 - (1 - self._bar_alpha) ** 3
        slide = self._px(_RISE * (1 - ease)) if self._moves else 0
        x = area_left + (area_right - area_left - width) // 2
        y = area_bottom - self._px(_GAP) - height + self._picture.margin + slide
        self._bar.paint(pixels, x, y, ease)

    def _draw_edge(self, now: float, passed: float) -> None:
        """Glow around the screen, only while Ultron is controlling the PC."""
        working = self._view is not None and self._view.kind == "working"
        lit = working or now < self._edge_until
        self._edge_alpha += passed / 0.18 if lit else -passed / _EDGE_FADE_S
        self._edge_alpha = min(1.0, max(0.0, self._edge_alpha))
        if self._edge_alpha <= 0:
            for strip in self._strips.values():
                strip.hide()
            return
        clock = now if self._moves else 0.0
        for name, strip in self._strips.items():
            x, y, _width, _height = self._edge.places[name]
            pixels = self._edge.frame(name, clock, MOODS["working"], 1.0)
            strip.paint(pixels, x, y, self._edge_alpha)
