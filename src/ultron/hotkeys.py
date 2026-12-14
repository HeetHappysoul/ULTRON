import threading
from collections.abc import Callable
from typing import Any, Self


def _key_name(key: Any) -> str | None:
    if isinstance(key, str):
        return key.lower()
    name = getattr(key, "name", None)
    if isinstance(name, str):
        return name.lower()
    char = getattr(key, "char", None)
    if isinstance(char, str):
        return char.lower()
    return None


class HotkeyListener:
    """Non-suppressing global hotkey listener with key-repeat filtering and Esc cancel."""

    def __init__(
        self,
        ptt_key: str,
        on_press: Callable[[], object],
        on_release: Callable[[], object],
        cancel_event: threading.Event,
        on_cancel: Callable[[], object] | None = None,
    ) -> None:
        self._ptt_key = ptt_key.strip().lower()
        self._on_press = on_press
        self._on_release = on_release
        self._cancel_event = cancel_event
        self._on_cancel = on_cancel
        self._lock = threading.Lock()
        self._ptt_down = False
        self._listener: Any = None

    def handle_press(self, key: Any) -> None:
        """Handle a key-down event without suppressing keys."""
        name = _key_name(key)
        if name == "esc":
            self._cancel_event.set()
            if self._on_cancel is not None:
                self._on_cancel()
            return

        if name == self._ptt_key:
            with self._lock:
                if self._ptt_down:
                    return
                self._ptt_down = True
            self._on_press()

    def handle_release(self, key: Any) -> None:
        """Handle a key-up event without suppressing keys."""
        name = _key_name(key)
        if name != self._ptt_key:
            return
        with self._lock:
            if not self._ptt_down:
                return
            self._ptt_down = False
        self._on_release()

    def start(self) -> None:
        """Start the pynput keyboard listener (lazy-imported)."""
        if self._listener is not None:
            return
        from pynput import keyboard

        listener = keyboard.Listener(
            on_press=self.handle_press,
            on_release=self.handle_release,
            suppress=False,
        )
        listener.start()
        self._listener = listener

    def stop(self) -> None:
        """Stop the keyboard listener if running."""
        listener = self._listener
        self._listener = None
        if listener is not None:
            listener.stop()

    def __enter__(self) -> Self:
        self.start()
        return self

    def __exit__(self, *_exc: object) -> None:
        self.stop()
