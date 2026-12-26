"""A small bar at the bottom of the screen: listening, what was heard, what was done.

It must never take the keyboard focus. If it did, "type hello" would type into the bar.
So the window cannot be activated, clicks pass through it, and it holds no controls.
"""

import queue
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

_SHOW_S = 4.0  # How long a finished reply stays up.
_MAX_SAID = 60
_MAX_REPLY = 110


@dataclass(frozen=True)
class BarView:
    """Everything the bar shows at one moment."""

    kind: str  # listening, thinking, done, question or problem
    main: str
    small: str = ""
    stay_s: float | None = _SHOW_S  # None means until something else happens.


LISTENING = BarView(
    "listening", "Listening", "Let go of the key when you're done", None
)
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

    def close(self) -> None: ...


class NoBar:
    """Used when the bar is off. Everything is still printed."""

    def show(self, view: BarView) -> None:
        """Do nothing."""

    def hide(self) -> None:
        """Do nothing."""

    def close(self) -> None:
        """Do nothing."""


_INK = "#15181D"
_EDGE = 0x453B34  # Windows wants blue, green, red.
_CORNERS = 33  # DWMWA_WINDOW_CORNER_PREFERENCE
_BORDER = 34  # DWMWA_BORDER_COLOR
_TEXT = "#F3F5F7"
_MUTED = "#98A2B0"
_COLOURS = {
    "listening": "#45D6B0",
    "thinking": "#E8B04A",
    "done": "#45D6B0",
    "question": "#6FA8FF",
    "problem": "#F0806A",
}
_WIDTH = 460
_LEFT = 62  # Room for the moving bars.
_PAD = 14
_GAP = 22  # Distance from the taskbar.
_FRAME_MS = 40
_IDLE_MS = 90
_STRIPES = (0.45, 0.75, 1.0, 0.7, 0.5)


class VoiceBar:
    """The real bar, drawn with Tk on its own thread.

    Tk may only be used from the thread that made it, so other threads just leave a
    message, and the bar picks it up.
    """

    def __init__(
        self, *, badge: str = "", level: Callable[[], float] | None = None
    ) -> None:
        self._badge = badge
        self.level = level or (lambda: 0.0)
        self._views: queue.Queue[BarView | None | str] = queue.Queue()
        self._ready = threading.Event()
        self.error: Exception | None = None
        self.window = 0
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def wait_ready(self, timeout: float = 5.0) -> bool:
        """Wait for the window. False means Ultron runs without a bar."""
        return self._ready.wait(timeout) and self.error is None

    def show(self, view: BarView) -> None:
        """Show something new."""
        self._views.put(view)

    def hide(self) -> None:
        """Clear the bar."""
        self._views.put(None)

    def close(self) -> None:
        """Remove the bar."""
        self._views.put("close")
        self._thread.join(3)

    def _run(self) -> None:
        try:
            _use_real_pixels()
            drawing = _Drawing(self._badge, lambda: self.level(), self._views)
            self.window = drawing.window
        except Exception as exc:  # noqa: BLE001 - Ultron must work without a bar
            self.error = exc
            self._ready.set()
            return
        self._ready.set()
        drawing.run()


class _Drawing:
    """Owns every Tk object. Lives and dies on the bar's thread."""

    def __init__(
        self,
        badge: str,
        level: Callable[[], float],
        views: "queue.Queue[BarView | None | str]",
    ) -> None:
        import tkinter as tk
        from tkinter import font

        self._badge, self._level, self._views = badge, level, views
        # Windows gives focus to the first window of a new program, whatever its style:
        # 9 of 10 starts in a test. So the first window stays hidden, and the bar is the
        # second one, which took it 0 of 10 times.
        self._hidden = tk.Tk()
        self._hidden.withdraw()
        self._hidden.update_idletasks()
        self._root = tk.Toplevel(self._hidden)
        self._scale = _screen_scale()
        self._root.overrideredirect(True)
        self._root.configure(bg=_INK)
        self._root.attributes("-topmost", True)
        self._root.attributes("-alpha", 0.0)
        width = self._px(_WIDTH)
        self._canvas = tk.Canvas(
            self._root, width=width, height=self._px(64), bg=_INK, highlightthickness=0
        )
        self._canvas.pack(fill="both", expand=True)
        self._big = font.Font(
            root=self._hidden, family="Segoe UI Semibold", size=-self._px(16)
        )
        self._little = font.Font(
            root=self._hidden, family="Segoe UI", size=-self._px(12)
        )
        self._view: BarView | None = None
        self._until: float | None = None
        self._stripes: list[int] = []
        self._loud = 0.0
        self._alpha = 0.0
        self._root.geometry(f"{width}x{self._px(64)}-4000-4000")
        self._root.update_idletasks()
        self.window = self._never_focus()

    def _px(self, size: float) -> int:
        return round(size * self._scale)

    def _never_focus(self) -> int:
        """Make the window impossible to activate, click or see in Alt+Tab."""
        if sys.platform != "win32":
            return 0
        import ctypes

        import win32con
        import win32gui

        window = win32gui.GetAncestor(self._root.winfo_id(), win32con.GA_ROOT)
        style = win32gui.GetWindowLong(window, win32con.GWL_EXSTYLE)
        style |= (
            win32con.WS_EX_NOACTIVATE
            | win32con.WS_EX_TOOLWINDOW
            | win32con.WS_EX_TRANSPARENT
            | win32con.WS_EX_LAYERED
            | win32con.WS_EX_TOPMOST
        )
        win32gui.SetWindowLong(window, win32con.GWL_EXSTYLE, style)
        rounded = ctypes.c_int(2)
        edge = ctypes.c_int(_EDGE)
        for attribute, value in ((_CORNERS, rounded), (_BORDER, edge)):
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                window, attribute, ctypes.byref(value), ctypes.sizeof(value)
            )
        return window

    def run(self) -> None:
        self._step()
        self._hidden.mainloop()

    def _step(self) -> None:
        """Pick up messages, then draw one frame."""
        try:
            while True:
                message = self._views.get_nowait()
                if message == "close":
                    self._hidden.destroy()
                    return
                self._change(message if isinstance(message, BarView) else None)
        except queue.Empty:
            pass
        if self._until is not None and time.monotonic() >= self._until:
            self._change(None)
        self._fade()
        self._animate()
        busy = self._view is not None or self._alpha > 0
        self._root.after(_FRAME_MS if busy else _IDLE_MS, self._step)

    def _change(self, view: BarView | None) -> None:
        self._view = view
        stay = view.stay_s if view is not None else None
        self._until = None if stay is None else time.monotonic() + stay
        if view is not None:
            self._draw(view)

    def _fade(self) -> None:
        goal = 0.97 if self._view is not None else 0.0
        if self._alpha == goal:
            return
        # Appear at once, because it answers a key press. Leave gently.
        self._alpha = goal if goal else max(0.0, self._alpha - 0.16)
        self._root.attributes("-alpha", self._alpha)

    def _draw(self, view: BarView) -> None:
        canvas, px = self._canvas, self._px
        canvas.delete("all")
        width, colour = px(_WIDTH), _COLOURS[view.kind]
        badge_room = self._little.measure(self._badge) + px(22) if self._badge else 0
        room = width - px(_LEFT) - px(_PAD) - badge_room
        top = px(_PAD - 2)
        if view.small:
            small = canvas.create_text(
                px(_LEFT),
                top,
                anchor="nw",
                text=view.small,
                fill=_MUTED,
                font=self._little,
                width=room,
            )
            top = canvas.bbox(small)[3] + px(2)
        main = canvas.create_text(
            px(_LEFT),
            top,
            anchor="nw",
            text=view.main,
            fill=_TEXT,
            font=self._big,
            width=room,
        )
        height = max(px(60), canvas.bbox(main)[3] + px(_PAD))
        if not view.small:
            canvas.move(
                main, 0, (height - canvas.bbox(main)[3] - canvas.bbox(main)[1]) // 2
            )
        self._stripes = []
        middle, gap = height // 2, px(7)
        for index in range(len(_STRIPES)):
            x = px(17) + index * gap
            self._stripes.append(
                canvas.create_line(
                    x,
                    middle,
                    x,
                    middle + 1,
                    fill=colour,
                    width=px(3.5),
                    capstyle="round",
                )
            )
        if self._badge:
            canvas.create_text(
                width - px(_PAD),
                height // 2,
                anchor="e",
                text=self._badge,
                fill=_MUTED,
                font=self._little,
            )
        self._place(width, height)

    def _place(self, width: int, height: int) -> None:
        left, _top, right, bottom = _work_area(self._root)
        x = left + (right - left - width) // 2
        y = bottom - height - self._px(_GAP)
        self._root.geometry(f"{width}x{height}+{x}+{y}")
        self._root.update_idletasks()
        if sys.platform == "win32":
            import win32con
            import win32gui

            # The "topmost" style alone does not move the window above the others.
            win32gui.SetWindowPos(
                self.window,
                win32con.HWND_TOPMOST,
                x,
                y,
                width,
                height,
                win32con.SWP_NOACTIVATE | win32con.SWP_SHOWWINDOW,
            )

    def _animate(self) -> None:
        if self._view is None or not self._stripes:
            return
        now = time.monotonic()
        kind = self._view.kind
        if kind == "listening":
            # Quick to rise and slow to fall, like a sound meter.
            level = min(1.0, self._level() * 6)
            self._loud = max(level, self._loud * 0.82)
            heights = [0.16 + self._loud * weight for weight in _STRIPES]
        elif kind == "thinking":
            turn = int(now * 7) % len(_STRIPES)
            heights = [
                0.55 if index == turn else 0.18 for index in range(len(_STRIPES))
            ]
        else:
            self._loud = 0.0
            heights = [0.16] * len(_STRIPES)
        middle = self._canvas.winfo_height() // 2
        for stripe, share in zip(self._stripes, heights, strict=True):
            x = self._canvas.coords(stripe)[0]
            half = max(1, self._px(15 * min(1.0, share)))
            self._canvas.coords(stripe, x, middle - half, x, middle + half)


def _use_real_pixels() -> None:
    """Draw sharply on a scaled screen. Affects only the bar's own thread."""
    if sys.platform == "win32":
        import ctypes

        per_monitor = ctypes.c_void_p(-4)
        ctypes.windll.user32.SetThreadDpiAwarenessContext(per_monitor)


def _screen_scale() -> float:
    if sys.platform != "win32":
        return 1.0
    import ctypes

    return max(1.0, ctypes.windll.user32.GetDpiForSystem() / 96)


def _work_area(root: Any) -> tuple[int, int, int, int]:
    """The main screen without the taskbar."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        area = wintypes.RECT()
        if ctypes.windll.user32.SystemParametersInfoW(0x30, 0, ctypes.byref(area), 0):
            return area.left, area.top, area.right, area.bottom
    return 0, 0, root.winfo_screenwidth(), root.winfo_screenheight()
