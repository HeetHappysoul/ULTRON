import contextlib
import ctypes
import os
import sys
import time
import webbrowser
from collections.abc import Iterator
from dataclasses import replace
from typing import Any

from ultron.apps import InstalledApp, WindowInfo, owns_window
from ultron.boxes import BoxFinder, TextBox
from ultron.hotkeys import OWN_KEY
from ultron.targets import Rect, Target, TargetFinder

_KEY_ALIASES: dict[str, str] = {
    "control": "ctrl",
    "escape": "esc",
    "return": "enter",
    "del": "delete",
    "win": "cmd",
    "windows": "cmd",
    "super": "cmd",
}


_DWMWA_CLOAKED = 14
_INPUT_KEYBOARD = 1
_KEY_UP = 0x0002
_KEY_UNICODE = 0x0004
_INPUT_SETTLE_S = 0.02
# Windows 11 Notepad repeats or drops letters that arrive faster than it can read them:
# "Hello World" became "ello ddddd". Exact tries out of 6: 0 at 3 ms, 5 at 6 ms, 6 at 12 ms.
_LETTER_GAP_S = 0.016
# The desktop and the taskbar belong to File Explorer, but are not its menus.
_NOT_MENUS = frozenset(
    ["Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "tooltips_class32"]
)
_SNAP_PICKER = "XamlExplorerHostIslandWindow"
_PICKER_WAIT_S = 0.8
_ALIVE_MS = 300
# Minimize, maximize and close, as Windows numbers the parts of a title bar.
_TITLE_BUTTONS = frozenset([8, 9, 20])
_UNUSED_KEY = 0xE8  # Listed as unassigned by Microsoft.


def _send_text(text: str) -> None:
    """Send characters instead of keys (SendInput with KEYEVENTF_UNICODE)."""
    from ctypes import wintypes

    class _KeyInput(ctypes.Structure):
        _fields_ = (
            ("wVk", wintypes.WORD),
            ("wScan", wintypes.WORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ctypes.c_size_t),
        )

    class _Input(ctypes.Structure):
        # The padding makes room for the larger mouse version of this structure.
        _fields_ = (("type", wintypes.DWORD), ("ki", _KeyInput), ("padding", ctypes.c_ubyte * 8))

    raw = text.encode("utf-16-le")
    units = [int.from_bytes(raw[i : i + 2], "little") for i in range(0, len(raw), 2)]
    events = [
        _Input(_INPUT_KEYBOARD, _KeyInput(0, unit, flags, 0, 0))
        for unit in units
        for flags in (_KEY_UNICODE, _KEY_UNICODE | _KEY_UP)
    ]
    if not events:
        return
    batch = (_Input * len(events))(*events)
    sent = ctypes.windll.user32.SendInput(len(events), batch, ctypes.sizeof(_Input))
    if sent != len(events):
        raise RuntimeError("Windows did not accept the typed text")


def _window_app_id(hwnd: int) -> str:
    from win32com.propsys import propsys, pscon

    try:
        store = propsys.SHGetPropertyStoreForWindow(hwnd, propsys.IID_IPropertyStore)
        return store.GetValue(pscon.PKEY_AppUserModel_ID).GetValue() or ""
    except Exception:  # noqa: BLE001 - most windows have no ID of their own
        return ""


@contextlib.contextmanager
def _real_pixels() -> Iterator[None]:
    """Use true screen positions on a scaled display, only for this block."""
    change = ctypes.windll.user32.SetThreadDpiAwarenessContext
    change.restype, change.argtypes = ctypes.c_void_p, (ctypes.c_void_p,)
    before = change(ctypes.c_void_p(-4))
    try:
        yield
    finally:
        change(before)


class WindowFrozenError(RuntimeError):
    """The window in front does not answer."""


class WindowsBackend:
    """Real Windows OSBackend using pywin32, pynput, os.startfile, and webbrowser."""

    def __init__(self) -> None:
        if sys.platform != "win32":
            raise RuntimeError("WindowsBackend is only supported on Windows")

        import pythoncom
        import win32api
        import win32con
        import win32gui
        import win32process
        from pynput import keyboard

        pythoncom.CoInitialize()  # Needed to read app IDs from windows.
        self._win32api = win32api
        self._win32con = win32con
        self._win32gui = win32gui
        self._win32process = win32process
        self._key_cls = keyboard.Key
        self._key_code_cls = keyboard.KeyCode
        self._controller = keyboard.Controller()
        self._boxes: BoxFinder | None = None
        self._target_finder: TargetFinder | None = None

    def _ask(self, hwnd: int, message: int, value: int = 0) -> int | None:
        """Send a window a message. None if it does not answer in time."""
        answer = ctypes.c_size_t(0)
        ok = ctypes.windll.user32.SendMessageTimeoutW(
            ctypes.c_void_p(hwnd), message, None, ctypes.c_void_p(value),
            self._win32con.SMTO_ABORTIFHUNG, _ALIVE_MS, ctypes.byref(answer),
        )
        return answer.value if ok else None

    def _need_answer(self) -> None:
        """Stop if the window in front is frozen.

        Reading a frozen window blocked Ultron for over a minute, and Esc could not help.
        """
        front = self.foreground_window()
        if front and self._ask(front, self._win32con.WM_NULL) is None:
            raise WindowFrozenError("window is frozen")

    def window_state(self, handle: int) -> str:
        """"asking" if a question blocks this window, "busy" if it is frozen, else ''."""
        if not self._win32gui.IsWindow(handle):
            return ""
        if not self._win32gui.IsWindowEnabled(handle):
            return "asking"
        return "busy" if self._ask(handle, self._win32con.WM_NULL) is None else ""

    def _show(self, handle: int, how: int) -> None:
        """Change a window without waiting for one that is frozen."""
        if self.window_state(handle) == "busy":
            self._win32gui.ShowWindowAsync(handle, how)
        else:
            self._win32gui.ShowWindow(handle, how)

    def _resolve_key(self, name: str) -> Any:
        normalized = name.strip().lower()
        key_name = _KEY_ALIASES.get(normalized, normalized)
        special = getattr(self._key_cls, key_name, None)
        if special is not None:
            return special
        if len(normalized) == 1:
            return self._key_code_cls.from_char(normalized)
        raise ValueError(f"Unsupported key: {name!r}")

    def _claim_input(self) -> None:
        """Let the next window come to the front.

        Windows only allows that for the program that sent the latest input. This taps a
        key code that no keyboard has, so nothing else reacts to it.
        """
        self._win32api.keybd_event(_UNUSED_KEY, 0, 0, 0)
        self._win32api.keybd_event(_UNUSED_KEY, 0, self._win32con.KEYEVENTF_KEYUP, 0)

    def launch(self, target: str) -> None:
        """Launch an allowlisted executable or command target."""
        self._claim_input()
        os.startfile(target)

    def hotkey(self, *keys: str) -> None:
        """Press a chord of keys using pynput keyboard Controller."""
        if not keys:
            raise ValueError("hotkey requires at least one key")
        if keys == ("esc",):
            # Marked as our own, because a real Esc is the user's way to stop Ultron.
            escape, up = self._win32con.VK_ESCAPE, self._win32con.KEYEVENTF_KEYUP
            self._win32api.keybd_event(escape, 1, 0, OWN_KEY)
            self._win32api.keybd_event(escape, 1, up, OWN_KEY)
            return
        resolved = [self._resolve_key(key) for key in keys]
        modifiers, final_key = resolved[:-1], resolved[-1]
        with self._controller.pressed(*modifiers):
            self._controller.tap(final_key)

    def type_text(self, text: str) -> None:
        """Type exactly this text, whatever Caps Lock or the keyboard layout says.

        Sending normal key presses typed "MUMBAI" for "mumbai" while Caps Lock was on.
        """
        for character in text:
            _send_text(character)
            time.sleep(_LETTER_GAP_S)

    def open_url(self, url: str) -> None:
        """Open a URL in the default system browser."""
        self._claim_input()
        webbrowser.open(url)

    def window(self, command: str) -> None:
        """Minimize, maximize or close the window in focus.

        Closing posts WM_CLOSE, the same as clicking X, so apps can still ask to save.
        """
        hwnd = self._win32gui.GetForegroundWindow()
        if not hwnd:
            raise RuntimeError("no window in focus")
        if command == "minimize":
            self._show(hwnd, self._win32con.SW_MINIMIZE)
        elif command == "maximize":
            self._show(hwnd, self._win32con.SW_MAXIMIZE)
        elif command in ("left", "right"):
            self._snap(hwnd, command)
        elif command == "close":
            self._win32gui.PostMessage(hwnd, self._win32con.WM_CLOSE, 0, 0)
        else:
            raise ValueError(f"Unsupported window command: {command!r}")

    def _snap(self, hwnd: int, side: str) -> None:
        """Snap a window, and close the picker Windows opens for the other half.

        The picker takes the focus, so the next command would go to it.
        """
        self.hotkey("win", side)
        for _ in range(int(_PICKER_WAIT_S / _INPUT_SETTLE_S)):
            time.sleep(_INPUT_SETTLE_S)
            front = self.foreground_window()
            if front != hwnd and front and self._win32gui.GetClassName(front) == _SNAP_PICKER:
                self.hotkey("esc")
                return

    def launch_installed(self, app: InstalledApp) -> None:
        """Launch a Start menu app by ID, the same way the Start menu does."""
        self._claim_input()
        os.startfile(f"shell:AppsFolder\\{app.app_id}")

    def app_windows(self, app: InstalledApp) -> list[WindowInfo]:
        """Open windows that belong to an app."""
        handles: list[int] = []
        self._win32gui.EnumWindows(lambda hwnd, _extra: handles.append(hwnd) or True, None)
        windows = (self._window_info(hwnd) for hwnd in handles if self._is_app_window(hwnd))
        return [window for window in windows if owns_window(app, window)]

    def app_in_front(self, app: InstalledApp) -> bool:
        """True when the window in focus belongs to an app."""
        hwnd = self._win32gui.GetForegroundWindow()
        return bool(hwnd) and owns_window(app, self._window_info(hwnd))

    def close_window(self, handle: int) -> None:
        """Ask one window to close, the same as clicking X."""
        self._win32gui.PostMessage(handle, self._win32con.WM_CLOSE, 0, 0)

    def foreground_window(self) -> int:
        """Handle of the window in focus, or 0."""
        return int(self._win32gui.GetForegroundWindow() or 0)

    def bring_to_front(self, handle: int) -> None:
        """Bring a window forward. The caller checks whether it worked.

        Sharing input with the window in front also works, but Windows refuses that
        when a Store app such as Calculator is in front.
        """
        if self._win32gui.IsIconic(handle):
            self._show(handle, self._win32con.SW_RESTORE)
        self._claim_input()
        time.sleep(_INPUT_SETTLE_S)
        try:
            self._win32gui.SetForegroundWindow(handle)
        except Exception:  # noqa: BLE001 - refused: use the way Alt+Tab does it
            ctypes.windll.user32.SwitchToThisWindow(handle, True)

    def page_address(self) -> str:
        """Address shown in the browser in focus, or ''."""
        for box in self.text_boxes():
            if box.is_address:
                return self._finder().text(box.key)
        return ""

    def text_boxes(self) -> list[TextBox]:
        """Text boxes in the window in focus. No other window is searched."""
        window = self.foreground_window()
        return self._finder().find(window) if window else []

    def _finder(self) -> BoxFinder:
        self._need_answer()
        if self._boxes is None:
            self._boxes = BoxFinder()
        return self._boxes

    def _places_to_look(self) -> list[int]:
        """Open menus first, then the window in front."""
        front = self.foreground_window()
        if not front:
            return []
        gui, con = self._win32gui, self._win32con
        _thread, program = self._win32process.GetWindowThreadProcessId(front)
        menus: list[int] = []

        def _check(hwnd: int, _extra: object) -> bool:
            if hwnd != front and gui.IsWindowVisible(hwnd):
                same = self._win32process.GetWindowThreadProcessId(hwnd)[1] == program
                titled = gui.GetWindowLong(hwnd, con.GWL_STYLE) & con.WS_CAPTION == con.WS_CAPTION
                left, top, right, bottom = gui.GetWindowRect(hwnd)
                big = right - left > 20 and bottom - top > 20
                other = gui.GetClassName(hwnd) not in _NOT_MENUS and not self._is_cloaked(hwnd)
                if same and big and other and not titled:
                    menus.append(hwnd)
            return True

        gui.EnumWindows(_check, None)
        return [*menus, front]

    def targets(self, *, words: bool = False) -> list[Target]:
        """What can be clicked in the window in front and its open menus."""
        finder = self._things()
        with _real_pixels():
            found: list[Target] = []
            places = self._places_to_look()
            for window in places:
                things = finder.find(window, self._visible(window), words=words)
                in_menu = window != places[-1]
                found += [replace(thing, in_menu=True) for thing in things] if in_menu else things
        return found

    def _things(self) -> TargetFinder:
        self._need_answer()
        if self._target_finder is None:
            self._target_finder = TargetFinder()
        return self._target_finder

    def focused(self) -> Target | None:
        """The button or box the keyboard is on."""
        with _real_pixels():
            places = self._places_to_look()
            return self._things().in_use(self._visible(places[-1])) if places else None

    def more_about(self, target: Target) -> Target:
        """Where a link leads, and whether a button only opens a menu."""
        return self._things().more_about(target)

    def _visible(self, window: int) -> Rect:
        """The part of a window that is on the screen."""
        metric = self._win32api.GetSystemMetrics
        left, top = metric(76), metric(77)  # All screens together.
        box = self._win32gui.GetWindowRect(window)
        return (max(box[0], left), max(box[1], top),
                min(box[2], left + metric(78)), min(box[3], top + metric(79)))

    def click(self, target: Target, how: str) -> str:
        """Click the middle of something. Returns what went wrong, or ''.

        It is looked up again first, because a page may have moved since it was found.
        """
        gui, con = self._win32gui, self._win32con
        with _real_pixels():
            places = self._places_to_look()
            if not places:
                return "screen changed"
            rect = TargetFinder.place_now(target, self._visible(places[-1]))
            for menu in places[:-1]:
                rect = rect or TargetFinder.place_now(target, self._visible(menu))
            if rect is None:
                return "screen changed"
            point = ((rect[0] + rect[2]) // 2, (rect[1] + rect[3]) // 2)
            there = gui.GetAncestor(gui.WindowFromPoint(point), con.GA_ROOT)
            if there not in places:
                return "something is in the way"
            spot = (point[1] & 0xFFFF) << 16 | (point[0] & 0xFFFF)
            on_title = self._ask(there, con.WM_NCHITTEST, spot) in _TITLE_BUTTONS
            # In an open menu, Windows reports what is behind it.
            if there == places[-1] and not on_title:
                free = self._things().free_point(target, rect)
                if free is None:
                    return "something is in the way"
                point = free
            self._win32api.SetCursorPos(point)
            time.sleep(_INPUT_SETTLE_S)
            left = (con.MOUSEEVENTF_LEFTDOWN, con.MOUSEEVENTF_LEFTUP)
            right = (con.MOUSEEVENTF_RIGHTDOWN, con.MOUSEEVENTF_RIGHTUP)
            swapped = bool(self._win32api.GetSystemMetrics(con.SM_SWAPBUTTON))
            buttons = right if (how == "right") != swapped else left
            for _ in range(2 if how == "double" else 1):
                for event in buttons:
                    self._win32api.mouse_event(event, 0, 0, 0, 0)
                    time.sleep(_INPUT_SETTLE_S)
        return ""

    def focus_box(self, key: int) -> None:
        """Put the cursor in a box from the last text_boxes() call."""
        self._finder().focus(key)

    def box_has_focus(self, key: int) -> bool:
        """True when typing would go into this box."""
        return self._finder().has_focus(key)

    def box_shows(self, key: int, text: str) -> bool | None:
        """Check that a box contains the text. None if it cannot be read."""
        return self._finder().shows(key, text)

    def focus_shows(self, text: str) -> bool | None:
        """Check the text next to the cursor. None if it cannot be read."""
        return self._finder().focus_shows(text)

    def _is_app_window(self, hwnd: int) -> bool:
        """A window the user can see: not a tooltip, a dialog or a suspended app."""
        gui, con = self._win32gui, self._win32con
        if not gui.IsWindowVisible(hwnd) or not gui.GetWindowText(hwnd):
            return False
        if gui.GetWindow(hwnd, con.GW_OWNER):
            return False
        if gui.GetWindowLong(hwnd, con.GWL_EXSTYLE) & con.WS_EX_TOOLWINDOW:
            return False
        return not self._is_cloaked(hwnd)

    @staticmethod
    def _is_cloaked(hwnd: int) -> bool:
        """True for windows Windows keeps but does not show."""
        cloaked = ctypes.c_int(0)
        ctypes.windll.dwmapi.DwmGetWindowAttribute(
            hwnd, _DWMWA_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked)
        )
        return cloaked.value != 0

    def _window_info(self, hwnd: int) -> WindowInfo:
        exe_path, process_id = self._process_info(hwnd)
        return WindowInfo(
            handle=hwnd,
            exe_path=exe_path,
            window_class=self._win32gui.GetClassName(hwnd),
            window_id=_window_app_id(hwnd),
            process_id=process_id,
            description=self._description(exe_path),
        )

    def _process_info(self, hwnd: int) -> tuple[str, str]:
        """Program path and packaged app ID, or empty text if Windows won't say."""
        try:
            _tid, pid = self._win32process.GetWindowThreadProcessId(hwnd)
            handle = self._win32api.OpenProcess(
                self._win32con.PROCESS_QUERY_LIMITED_INFORMATION, False, pid
            )
        except Exception:  # noqa: BLE001 - a protected program is simply not matched
            return "", ""
        try:
            length = ctypes.c_uint32(256)
            buffer = ctypes.create_unicode_buffer(length.value)
            failed = ctypes.windll.kernel32.GetApplicationUserModelId(
                ctypes.c_void_p(int(handle)), ctypes.byref(length), buffer
            )
            path = self._win32process.GetModuleFileNameEx(handle, 0)
            return path, "" if failed else buffer.value
        except Exception:  # noqa: BLE001 - see above
            return "", ""
        finally:
            self._win32api.CloseHandle(handle)

    def _description(self, exe_path: str) -> str:
        """The program's own name for itself, e.g. "Visual Studio Code"."""
        try:
            language, codepage = self._win32api.GetFileVersionInfo(
                exe_path, "\\VarFileInfo\\Translation"
            )[0]
            key = f"\\StringFileInfo\\{language:04x}{codepage:04x}\\FileDescription"
            return self._win32api.GetFileVersionInfo(exe_path, key) or ""
        except Exception:  # noqa: BLE001 - many programs have no description
            return ""

    def lock(self) -> None:
        """Lock the PC. Windows ignores a simulated Win+L, so this calls the API."""
        if not ctypes.windll.user32.LockWorkStation():
            raise RuntimeError("Windows refused to lock the PC")

    def foreground_title(self) -> str:
        """Return the foreground window title, or '' on error."""
        try:
            hwnd = self._win32gui.GetForegroundWindow()
            return self._win32gui.GetWindowText(hwnd) if hwnd else ""
        except Exception:  # noqa: BLE001 - foreground query must return "" on any Win32 error
            return ""

    def foreground_class(self) -> str:
        """The kind of window in front, or '' on error. Every classic console has the same."""
        try:
            return str(self._win32gui.GetClassName(self._win32gui.GetForegroundWindow()))
        except Exception:  # noqa: BLE001 - foreground query must return "" on any Win32 error
            return ""

    def foreground_process(self) -> str:
        """Return lowercase foreground executable name (e.g. 'chrome.exe'), or '' on error."""
        try:
            hwnd = self._win32gui.GetForegroundWindow()
            if not hwnd:
                return ""
            _tid, pid = self._win32process.GetWindowThreadProcessId(hwnd)
            if pid <= 0:
                return ""
            handle = self._win32api.OpenProcess(
                self._win32con.PROCESS_QUERY_LIMITED_INFORMATION,
                False,
                pid,
            )
            try:
                exe_path = self._win32process.GetModuleFileNameEx(handle, 0)
            finally:
                self._win32api.CloseHandle(handle)
            return os.path.basename(exe_path).lower()
        except Exception:  # noqa: BLE001 - foreground query must return "" on any Win32 error
            return ""
