import queue
import threading
from dataclasses import dataclass
from types import SimpleNamespace

from ultron.hotkeys import OWN_KEY, HotkeyListener, _not_ours


@dataclass(frozen=True)
class _FakeKey:
    name: str


def test_hotkey_listener_enqueues_press_release_and_never_suppresses() -> None:
    events: queue.Queue[str | None] = queue.Queue()
    cancel_event = threading.Event()
    listener = HotkeyListener(
        ptt_key="ctrl_r",
        event_queue=events,
        cancel_event=cancel_event,
    )

    assert listener.handle_press(_FakeKey("ctrl_r")) is None
    assert listener.handle_release(_FakeKey("ctrl_r")) is None
    assert [events.get_nowait(), events.get_nowait()] == ["press", "release"]
    assert events.empty()
    assert not cancel_event.is_set()


def test_hotkey_listener_ignores_key_repeat_and_only_enqueues() -> None:
    events: queue.Queue[str | None] = queue.Queue()
    cancel_event = threading.Event()
    listener = HotkeyListener(
        ptt_key="ctrl_r",
        event_queue=events,
        cancel_event=cancel_event,
    )

    for _ in range(5):
        assert listener.handle_press(_FakeKey("ctrl_r")) is None
    assert events.qsize() == 1
    assert events.get_nowait() == "press"

    assert listener.handle_release(_FakeKey("ctrl_r")) is None
    assert listener.handle_release(_FakeKey("ctrl_r")) is None
    assert events.qsize() == 1
    assert events.get_nowait() == "release"

    assert listener.handle_press(_FakeKey("ctrl_r")) is None
    assert events.get_nowait() == "press"


def test_hotkey_listener_esc_enqueues_cancel_and_sets_cancel_event() -> None:
    events: queue.Queue[str | None] = queue.Queue()
    cancel_event = threading.Event()
    listener = HotkeyListener(
        ptt_key="ctrl_r",
        event_queue=events,
        cancel_event=cancel_event,
    )

    assert listener.handle_press(_FakeKey("space")) is None
    assert events.empty()
    assert not cancel_event.is_set()

    assert listener.handle_press(_FakeKey("esc")) is None
    assert cancel_event.is_set()
    assert events.get_nowait() == "cancel"
    assert events.empty()


def test_only_ultrons_own_escape_is_ignored() -> None:
    """A real Esc must always stop Ultron, whoever sent it."""
    assert _not_ours(0, SimpleNamespace(dwExtraInfo=None))
    assert _not_ours(0, SimpleNamespace(dwExtraInfo=1234))
    assert not _not_ours(0, SimpleNamespace(dwExtraInfo=OWN_KEY))
