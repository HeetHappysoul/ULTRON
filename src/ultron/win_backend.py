import os
import sys
import webbrowser
from typing import Any

_KEY_ALIASES: dict[str, str] = {
    "control": "ctrl",
    "escape": "esc",
    "return": "enter",
    "del": "delete",
    "win": "cmd",
    "windows": "cmd",
    "super": "cmd",
}


class WindowsBackend:
    """Real Windows OSBackend using pywin32, pynput, os.startfile, and webbrowser."""

    def __init__(self) -> None:
        if sys.platform != "win32":
            raise RuntimeError("WindowsBackend is only supported on Windows")

        import win32api
        import win32con
        import win32gui
        import win32process
        from pynput import keyboard

        self._win32api = win32api
        self._win32con = win32con
        self._win32gui = win32gui
        self._win32process = win32process
        self._key_cls = keyboard.Key
        self._key_code_cls = keyboard.KeyCode
        self._controller = keyboard.Controller()

    def _resolve_key(self, name: str) -> Any:
        normalized = name.strip().lower()
        key_name = _KEY_ALIASES.get(normalized, normalized)
        special = getattr(self._key_cls, key_name, None)
        if special is not None:
            return special
        if len(normalized) == 1:
            return self._key_code_cls.from_char(normalized)
        raise ValueError(f"Unsupported key: {name!r}")

    def launch(self, target: str) -> None:
        """Launch an allowlisted executable or command target."""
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
        """Type Unicode text using pynput keyboard Controller."""
        self._controller.type(text)

    def open_url(self, url: str) -> None:
        """Open a URL in the default system browser."""
        webbrowser.open(url)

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
