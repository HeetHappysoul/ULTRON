import os
import sys
import time
import webbrowser
from typing import Any

from ultron.apps import InstalledApp, WindowInfo, owns_window
from ultron.boxes import BoxFinder, TextBox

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
_UNUSED_KEY = 0xE8  # Listed as unassigned by Microsoft.


def _send_text(text: str) -> None:
    """Send characters instead of keys (SendInput with KEYEVENTF_UNICODE)."""
    import ctypes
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
            self._win32gui.ShowWindow(hwnd, self._win32con.SW_MINIMIZE)
        elif command == "maximize":
            self._win32gui.ShowWindow(hwnd, self._win32con.SW_MAXIMIZE)
        elif command == "close":
            self._win32gui.PostMessage(hwnd, self._win32con.WM_CLOSE, 0, 0)
        else:
            raise ValueError(f"Unsupported window command: {command!r}")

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
        import ctypes

        if self._win32gui.IsIconic(handle):
            self._win32gui.ShowWindow(handle, self._win32con.SW_RESTORE)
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
        if self._boxes is None:
            self._boxes = BoxFinder()
        return self._boxes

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
        import ctypes

        gui, con = self._win32gui, self._win32con
        if not gui.IsWindowVisible(hwnd) or not gui.GetWindowText(hwnd):
            return False
        if gui.GetWindow(hwnd, con.GW_OWNER):
            return False
        if gui.GetWindowLong(hwnd, con.GWL_EXSTYLE) & con.WS_EX_TOOLWINDOW:
            return False
        cloaked = ctypes.c_int(0)
        ctypes.windll.dwmapi.DwmGetWindowAttribute(
            hwnd, _DWMWA_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked)
        )
        return cloaked.value == 0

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
        import ctypes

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
        import ctypes

        if not ctypes.windll.user32.LockWorkStation():
            raise RuntimeError("Windows refused to lock the PC")

    def foreground_title(self) -> str:
        """Return the foreground window title, or '' on error."""
        try:
            hwnd = self._win32gui.GetForegroundWindow()
            return self._win32gui.GetWindowText(hwnd) if hwnd else ""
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
