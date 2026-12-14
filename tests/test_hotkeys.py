import threading
from dataclasses import dataclass

from ultron.hotkeys import HotkeyListener


@dataclass(frozen=True)
class _FakeKey:
    name: str


def test_hotkey_listener_maps_ptt_press_release_and_never_suppresses() -> None:
    events: list[str] = []
    cancel_event = threading.Event()
    listener = HotkeyListener(
        ptt_key="ctrl_r",
        on_press=lambda: events.append("press"),
        on_release=lambda: events.append("release"),
        cancel_event=cancel_event,
    )

    assert listener.handle_press(_FakeKey("ctrl_r")) is None
    assert listener.handle_release(_FakeKey("ctrl_r")) is None
    assert events == ["press", "release"]
    assert not cancel_event.is_set()


def test_hotkey_listener_ignores_key_repeat() -> None:
    press_count = 0
    release_count = 0
    cancel_event = threading.Event()

    def on_press() -> None:
        nonlocal press_count
        press_count += 1

    def on_release() -> None:
        nonlocal release_count
        release_count += 1

    listener = HotkeyListener(
        ptt_key="ctrl_r",
        on_press=on_press,
        on_release=on_release,
        cancel_event=cancel_event,
    )

    for _ in range(5):
        assert listener.handle_press(_FakeKey("ctrl_r")) is None
    assert press_count == 1

    assert listener.handle_release(_FakeKey("ctrl_r")) is None
    assert listener.handle_release(_FakeKey("ctrl_r")) is None
    assert release_count == 1

    assert listener.handle_press(_FakeKey("ctrl_r")) is None
    assert press_count == 2


def test_hotkey_listener_esc_sets_cancel_event_and_calls_callback() -> None:
    events: list[str] = []
    cancel_event = threading.Event()
    listener = HotkeyListener(
        ptt_key="ctrl_r",
        on_press=lambda: events.append("press"),
        on_release=lambda: events.append("release"),
        cancel_event=cancel_event,
        on_cancel=lambda: events.append("cancel"),
    )

    assert listener.handle_press(_FakeKey("space")) is None
    assert not cancel_event.is_set()

    assert listener.handle_press(_FakeKey("esc")) is None
    assert cancel_event.is_set()
    assert events == ["cancel"]
