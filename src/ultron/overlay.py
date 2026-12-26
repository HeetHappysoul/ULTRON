"""See-through windows that can never be clicked or take the focus (Windows only)."""

import ctypes
from ctypes import wintypes
from typing import Any

import numpy as np
from numpy.typing import NDArray

_CLASS = "UltronOverlay"
_CORNER_ALPHA = 1  # AC_SRC_ALPHA
_USE_ALPHA = 2  # ULW_ALPHA


class _Header(ctypes.Structure):
    _fields_ = (
        ("size", wintypes.DWORD),
        ("width", wintypes.LONG),
        ("height", wintypes.LONG),
        ("planes", wintypes.WORD),
        ("bits", wintypes.WORD),
        ("compression", wintypes.DWORD),
        ("image", wintypes.DWORD),
        ("x", wintypes.LONG),
        ("y", wintypes.LONG),
        ("used", wintypes.DWORD),
        ("important", wintypes.DWORD),
    )


class _Blend(ctypes.Structure):
    _fields_ = (
        ("op", ctypes.c_ubyte),
        ("flags", ctypes.c_ubyte),
        ("alpha", ctypes.c_ubyte),
        ("format", ctypes.c_ubyte),
    )


def _libraries() -> tuple[Any, Any]:
    """Private copies, so these types never affect other users of the same libraries."""
    user, gdi = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32")
    gdi.CreateCompatibleDC.restype = wintypes.HDC
    gdi.CreateCompatibleDC.argtypes = (wintypes.HDC,)
    gdi.CreateDIBSection.restype = wintypes.HBITMAP
    gdi.CreateDIBSection.argtypes = (
        wintypes.HDC,
        ctypes.c_void_p,
        wintypes.UINT,
        ctypes.POINTER(ctypes.c_void_p),
        wintypes.HANDLE,
        wintypes.DWORD,
    )
    gdi.SelectObject.restype = wintypes.HGDIOBJ
    gdi.SelectObject.argtypes = (wintypes.HDC, wintypes.HGDIOBJ)
    gdi.DeleteObject.argtypes = (wintypes.HGDIOBJ,)
    gdi.DeleteDC.argtypes = (wintypes.HDC,)
    gdi.SetTextColor.argtypes = (wintypes.HDC, wintypes.COLORREF)
    gdi.SetBkMode.argtypes = (wintypes.HDC, ctypes.c_int)
    gdi.CreateFontW.restype = wintypes.HFONT
    user.DrawTextW.argtypes = (
        wintypes.HDC,
        wintypes.LPCWSTR,
        ctypes.c_int,
        ctypes.POINTER(wintypes.RECT),
        wintypes.UINT,
    )
    user.UpdateLayeredWindow.argtypes = (
        wintypes.HWND,
        wintypes.HDC,
        ctypes.POINTER(wintypes.POINT),
        ctypes.POINTER(wintypes.SIZE),
        wintypes.HDC,
        ctypes.POINTER(wintypes.POINT),
        wintypes.COLORREF,
        ctypes.POINTER(_Blend),
        wintypes.DWORD,
    )
    return user, gdi


class _Canvas:
    """Pixels that both numpy and Windows can write to."""

    def __init__(self, gdi: Any, width: int, height: int) -> None:
        self._gdi = gdi
        self.width, self.height = width, height
        header = _Header(
            ctypes.sizeof(_Header), width, -height, 1, 32, 0, 0, 0, 0, 0, 0
        )
        bits = ctypes.c_void_p()
        self.dc = gdi.CreateCompatibleDC(None)
        self._bitmap = gdi.CreateDIBSection(
            self.dc, ctypes.byref(header), 0, ctypes.byref(bits), None, 0
        )
        if not self._bitmap or not bits.value:
            raise RuntimeError("Windows gave no memory to draw in")
        self._before = gdi.SelectObject(self.dc, self._bitmap)
        memory = (ctypes.c_ubyte * (width * height * 4)).from_address(bits.value)
        self.pixels = np.frombuffer(memory, dtype=np.uint8).reshape(height, width, 4)

    def close(self) -> None:
        self._gdi.SelectObject(self.dc, self._before)
        self._gdi.DeleteObject(self._bitmap)
        self._gdi.DeleteDC(self.dc)


class Overlay:
    """One see-through window, always on top. Use it only from the thread that made it."""

    def __init__(self) -> None:
        import win32con
        import win32gui

        self._gui, self._con = win32gui, win32con
        self._user, self._gdi = _libraries()
        register_class()
        self.window = win32gui.CreateWindowEx(
            win32con.WS_EX_LAYERED
            | win32con.WS_EX_TRANSPARENT
            | win32con.WS_EX_NOACTIVATE
            | win32con.WS_EX_TOOLWINDOW
            | win32con.WS_EX_TOPMOST,
            _CLASS,
            "",
            win32con.WS_POPUP,
            0,
            0,
            1,
            1,
            0,
            0,
            0,
            None,
        )
        self._canvas: _Canvas | None = None
        self._painted: NDArray[np.uint8] | None = None
        self.shown = False

    def paint(
        self, pixels: NDArray[np.uint8], x: int, y: int, alpha: float = 1.0
    ) -> None:
        """Show these pixels with their top left corner at x, y."""
        height, width = pixels.shape[:2]
        canvas = self._canvas
        if canvas is None or (canvas.width, canvas.height) != (width, height):
            if canvas is not None:
                canvas.close()
            canvas = self._canvas = _Canvas(self._gdi, width, height)
            self._painted = None
        if pixels is not self._painted:  # A picture that only fades needs no copying.
            canvas.pixels[:] = pixels
            self._painted = pixels
        blend = _Blend(0, 0, round(255 * min(1.0, max(0.0, alpha))), _CORNER_ALPHA)
        self._user.UpdateLayeredWindow(
            self.window,
            None,
            ctypes.byref(wintypes.POINT(x, y)),
            ctypes.byref(wintypes.SIZE(width, height)),
            canvas.dc,
            ctypes.byref(wintypes.POINT(0, 0)),
            0,
            ctypes.byref(blend),
            _USE_ALPHA,
        )
        if not self.shown:
            self.raise_up()
            self.shown = True

    def raise_up(self) -> None:
        """Show it above everything, without activating it."""
        con = self._con
        self._gui.SetWindowPos(
            self.window,
            con.HWND_TOPMOST,
            0,
            0,
            0,
            0,
            con.SWP_NOACTIVATE | con.SWP_NOMOVE | con.SWP_NOSIZE | con.SWP_SHOWWINDOW,
        )

    def hide(self) -> None:
        if self.shown:
            self._gui.ShowWindow(self.window, self._con.SW_HIDE)
            self.shown = False

    def close(self) -> None:
        self._gui.DestroyWindow(self.window)
        if self._canvas is not None:
            self._canvas.close()
            self._canvas = None


_registered = False


def register_class() -> None:
    """Tell Windows about this kind of window once."""
    global _registered
    if _registered:
        return
    import win32gui

    kind = win32gui.WNDCLASS()
    kind.lpszClassName = _CLASS
    kind.lpfnWndProc = win32gui.DefWindowProc
    win32gui.RegisterClass(kind)
    _registered = True


class Lettering:
    """Turns text into coverage from 0 to 1, with Windows' own fonts."""

    def __init__(self, size: int, weight: int, family: str = "Segoe UI") -> None:
        self._user, self._gdi = _libraries()
        smooth = 4  # ANTIALIASED_QUALITY: grey edges, which can be tinted
        self._font = self._gdi.CreateFontW(
            -size, 0, 0, 0, weight, 0, 0, 0, 1, 0, 0, smooth, 0, family
        )

    def draw(self, text: str, max_width: int) -> NDArray[np.float32]:
        """Draw text on as many lines as it needs."""
        wrap = 0x10 | 0x800  # DT_WORDBREAK | DT_NOPREFIX
        area = wintypes.RECT(0, 0, max_width, 0)
        probe = _Canvas(self._gdi, 1, 1)
        self._gdi.SelectObject(probe.dc, self._font)
        self._user.DrawTextW(probe.dc, text, -1, ctypes.byref(area), wrap | 0x400)
        probe.close()
        canvas = _Canvas(self._gdi, max(1, area.right + 2), max(1, area.bottom))
        canvas.pixels[:] = 0
        self._gdi.SelectObject(canvas.dc, self._font)
        self._gdi.SetTextColor(canvas.dc, 0xFFFFFF)
        self._gdi.SetBkMode(canvas.dc, 1)
        self._user.DrawTextW(canvas.dc, text, -1, ctypes.byref(area), wrap)
        self._gdi.GdiFlush()
        ink = canvas.pixels[..., 1].astype(np.float32) / 255
        canvas.close()
        return ink

    def close(self) -> None:
        self._gdi.DeleteObject(self._font)


def use_real_pixels() -> None:
    """Draw sharply on a scaled screen. Affects only the calling thread."""
    ctypes.windll.user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))


def screen_scale() -> float:
    return max(1.0, ctypes.windll.user32.GetDpiForSystem() / 96)


def screen_size() -> tuple[int, int]:
    metrics = ctypes.windll.user32.GetSystemMetrics
    return metrics(0), metrics(1)


def work_area() -> tuple[int, int, int, int]:
    """The main screen without the taskbar."""
    area = wintypes.RECT()
    ctypes.windll.user32.SystemParametersInfoW(0x30, 0, ctypes.byref(area), 0)
    return area.left, area.top, area.right, area.bottom


def animations_on() -> bool:
    """False if the user turned animations off in Windows' accessibility settings."""
    on = wintypes.BOOL(True)
    ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(on), 0)
    return bool(on.value)


def handle_messages() -> None:
    """Let Windows deliver what it has for this thread's windows."""
    import win32gui

    win32gui.PumpWaitingMessages()
