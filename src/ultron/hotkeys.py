import queue
import threading
from typing import Any, Self

OWN_KEY = 0x554C5452  # Marks an Esc that Ultron itself pressed.


def _not_ours(_message: int, data: Any) -> bool:
    return data.dwExtraInfo != OWN_KEY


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


def is_known_key(name: str) -> bool:
    """Check a talk key from the config. A typo would otherwise just never react."""
    key = name.strip().lower()
    try:
        from pynput import keyboard
    except ImportError:
        return True  # Not on Windows: nothing to listen to anyway.
    return len(key) == 1 or hasattr(keyboard.Key, key)


class HotkeyListener:
    """Non-suppressing global hotkey listener enqueueing press/release/cancel events."""

    def __init__(
        self,
        ptt_key: str,
        event_queue: queue.Queue[str | None],
        cancel_event: threading.Event | None = None,
    ) -> None:
        self._ptt_key = ptt_key.strip().lower()
        self._event_queue = event_queue
        self._cancel_event = cancel_event
        self._lock = threading.Lock()
        self._ptt_down = False
        self._listener: Any = None

    def handle_press(self, key: Any) -> None:
        """Handle a key-down event instantly by enqueueing an event."""
        name = _key_name(key)
        if name == "esc":
            if self._cancel_event is not None:
                self._cancel_event.set()
            self._event_queue.put("cancel")
            return

        if name == self._ptt_key:
            with self._lock:
                if self._ptt_down:
                    return
                self._ptt_down = True
            self._event_queue.put("press")

    def handle_release(self, key: Any) -> None:
        """Handle a key-up event instantly by enqueueing an event."""
        name = _key_name(key)
        if name != self._ptt_key:
            return
        with self._lock:
            if not self._ptt_down:
                return
            self._ptt_down = False
        self._event_queue.put("release")

    def start(self) -> None:
        """Start the pynput keyboard listener (lazy-imported)."""
        if self._listener is not None:
            return
        from pynput import keyboard

        listener = keyboard.Listener(
            on_press=self.handle_press,
            on_release=self.handle_release,
            suppress=False,
            win32_event_filter=_not_ours,  # Other systems ignore this.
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
