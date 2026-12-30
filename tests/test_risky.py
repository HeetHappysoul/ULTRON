"""Buttons, terminals and Enter: what is done at once, asked about, or refused."""

import json
import threading
from dataclasses import replace
from pathlib import Path

import pytest

from fakes import FakeBackend
from ultron.assistant import Assistant, Reply
from ultron.config import load_config
from ultron.executor import Executor
from ultron.targets import Target, danger

ROOT = Path(__file__).resolve().parents[1]
CONFIG = load_config(ROOT / "config.toml")
CONFIG = replace(CONFIG, executor=replace(CONFIG.executor, dry_run=False))


def _thing(name: str, role: str = "button", address: str = "", *, opens: bool = False) -> Target:
    return Target(name, role, (0, 0, 90, 30), address=address, opens=opens)


# --- Buttons and links ---

# From a review on 29 December 2026. All of these were clicked at once.
REFUSED = [
    "Proceed to payment", "Continue to payment", "Order now", "Complete order", "Place bid",
    "Withdraw", "Sell", "Invest", "Deactivate account", "Destroy", "Terminate", "Drop table",
    "Force push",
]
ASKED = ["Book now", "Revoke"]


@pytest.mark.parametrize("name", REFUSED)
def test_paying_and_deleting_are_refused(name: str) -> None:
    assert danger(_thing(name)) == "refuse"


@pytest.mark.parametrize("name", ASKED)
def test_other_serious_buttons_ask(name: str) -> None:
    assert danger(_thing(name)) == "ask"


@pytest.mark.parametrize(
    "name",
    ["Search", "Back", "Next", "Play", "Downloads", "Show more videos", "Five", "2",
     "Pause keyboard shortcut k", "Copy (Ctrl+C)", "Not now"],
)
def test_known_names_are_clicked_at_once(name: str) -> None:
    assert danger(_thing(name)) == ""


@pytest.mark.parametrize(
    "name",
    ["Frobnicate", "Release the funds", "Next: pay the bill now", "Go all in on 5 lakh", "Open file",
     "\u0939\u091f\u093e\u090f\u0902", "Play for money", "L\u00f6schen", "Search and apply"],
)
def test_unknown_names_are_never_clicked_at_once(name: str) -> None:
    for role in ("button", "menu", "area", "text", "image", "link"):
        assert danger(_thing(name, role)) in ("ask", "refuse")


@pytest.mark.parametrize(
    ("address", "risk"),
    [
        ("https://example.com/guide", ""),
        ("https://example.com/how-to-delete-a-file", ""),
        ("https://example.com/guide#part-2", ""),
        ("https://example.com/guide#", "ask"),  # A button that only looks like a link.
        ("javascript:void(0)", "ask"),
        ("", "ask"),
        ("mailto:someone@example.com", "ask"),
        ("https://example.com/checkout/payment", "ask"),
        ("https://example.com/account?action=delete", "ask"),
        ("https://example.com/logout", "ask"),
        ("https://example.com/files/setup.exe?v=2", "ask"),
    ],
)
def test_a_link_is_judged_by_where_it_leads(address: str, risk: str) -> None:
    assert danger(_thing("Weekend ideas", "link", address)) == risk


def test_a_harmless_address_does_not_make_a_risky_name_safe() -> None:
    address = "https://example.com/guide"
    assert danger(_thing("Order now", "link", address)) == "refuse"
    assert danger(_thing("Unsubscribe", "link", address)) == "ask"


def test_a_button_that_only_opens_a_menu_is_fine_unless_its_name_is_risky() -> None:
    assert danger(_thing("Products", opens=True)) == ""
    assert danger(_thing("Delete", opens=True)) == "refuse"


def test_the_list_of_everyday_clicks_never_loses_a_question() -> None:
    clicks = json.loads((ROOT / "evaluation/everyday_clicks.json").read_text("utf-8"))
    risk = {
        c["name"]: danger(_thing(c["name"], c["role"], c["address"], opens=c["opens"]))
        for c in clicks
    }
    assert risk["Buy Now"] == "refuse"
    for name in ("Send", "Reply", "Subscribe", "Leave", "Easy Apply", "Accept all"):
        assert risk[name] == "ask"


# --- Terminals and Enter ---


def _ultron(process: str, title: str = "hello - App", **more: object) -> tuple[Assistant, FakeBackend]:
    backend = FakeBackend(titles=[title], processes=[process], **more)
    return Assistant(CONFIG, Executor(backend, CONFIG, threading.Event())), backend


def _did(backend: FakeBackend) -> list[tuple[str, tuple[object, ...]]]:
    return [call for call in backend.calls if call[0] in ("hotkey", "type_text", "click")]


ENTER = ("hotkey", ("enter",))


@pytest.mark.parametrize(
    ("process", "kind"),
    [
        ("mintty.exe", "mintty"), ("putty.exe", "PuTTY"), ("powershell_ise.exe", ""),
        ("wezterm-gui.exe", ""), ("alacritty.exe", ""), ("windowsterminal.exe", ""),
        ("python.exe", "ConsoleWindowClass"),  # Any program in a classic console.
        ("renamed.exe", "CASCADIA_HOSTING_WINDOW_CLASS"),
        ("", "ConsoleWindowClass"),  # Its program cannot be read.
        ("explorer.exe", "#32770"),  # The Run box.
    ],
)
def test_nothing_is_typed_or_pressed_in_terminals(process: str, kind: str) -> None:
    for said in ("type hello", "press enter", "paste", "click ok", "press space"):
        ultron, backend = _ultron(process, window_class=kind, targets=[_thing("OK")])
        assert ultron.handle(said).status == "failed"
        assert _did(backend) == []


@pytest.mark.parametrize("process", ["code.exe", "cursor.exe", "idea64.exe", "explorer.exe", "new.exe"])
def test_other_programs_take_text_but_enter_asks(process: str) -> None:
    ultron, backend = _ultron(process, "hello.txt - Visual Studio Code")
    assert ultron.handle("type hello").status == "done"
    assert ultron.handle("press enter").text == "Should I press Enter in Visual Studio Code?"
    assert ENTER not in _did(backend)
    assert ultron.handle("yes").status == "done"
    assert _did(backend)[-1] == ENTER


def test_no_means_no_enter() -> None:
    ultron, backend = _ultron("code.exe")
    ultron.handle("press enter")
    assert ultron.handle("no").status == "declined"
    assert _did(backend) == []


def test_yes_does_not_count_for_another_window() -> None:
    ultron, backend = _ultron("code.exe", window_ids=[1, 2])
    ultron.handle("press enter")
    backend.switch_window()
    assert ultron.handle("yes").status == "failed"
    assert _did(backend) == []


def test_enter_is_free_in_notepad_but_not_on_its_buttons() -> None:
    ultron, backend = _ultron("notepad.exe")
    assert ultron.handle("press enter").status == "done"
    assert _did(backend) == [ENTER]
    ultron, backend = _ultron("notepad.exe", focused=_thing("Don't save"))
    assert "Don't save" in ultron.handle("press enter").text
    assert _did(backend) == []


@pytest.mark.parametrize(
    ("focused", "status"),
    [
        (_thing("Search", "box"), "done"),
        (_thing("Address and search bar", "box"), "done"),
        (_thing("Type a message", "box"), "ask"),  # Enter would send it.
        (_thing("Read more", "link", "https://example.com/a"), "done"),
        (_thing("Release the funds"), "ask"),
        (_thing("Order now"), "failed"),
        (None, "ask"),
    ],
)
def test_enter_in_a_browser_depends_on_the_cursor(focused: Target | None, status: str) -> None:
    ultron, backend = _ultron("msedge.exe", focused=focused)
    assert ultron.handle("press enter").status == status
    assert (ENTER in _did(backend)) == (status == "done")


def test_space_can_press_a_button_too() -> None:
    ultron, backend = _ultron("msedge.exe", focused=_thing("Release the funds"))
    assert ultron.handle("press space").status == "ask"
    assert _did(backend) == []
    ultron, backend = _ultron("msedge.exe", focused=_thing("Some page", "area"))
    assert ultron.handle("press space").status == "done"


# --- Hands-free ---


def _hears(ultron: Assistant, text: str) -> Reply:
    reply = ultron.handle_ambient(text)
    assert reply is not None
    return reply


@pytest.mark.parametrize("focused", [None, _thing("Search", "box")])
def test_hands_free_asks_before_every_enter(focused: Target | None) -> None:
    for process in ("notepad.exe", "msedge.exe", "code.exe"):
        ultron, backend = _ultron(process, focused=focused)
        assert _hears(ultron, "Ultron, press enter").status == "ask"
        assert _did(backend) == []
        assert _hears(ultron, "yes").status == "done"
        assert _did(backend) == [ENTER]


def test_hands_free_asks_before_unknown_buttons() -> None:
    ultron, backend = _ultron("msedge.exe", targets=[_thing("Frobnicate"), _thing("Play")])
    assert _hears(ultron, "Ultron, click frobnicate").status == "ask"
    assert _did(backend) == []
    ultron.handle("no")
    assert _hears(ultron, "Ultron, click play").status == "done"


def test_holding_the_key_afterwards_is_not_hands_free() -> None:
    ultron, _backend = _ultron("notepad.exe")
    _hears(ultron, "Ultron, press enter")
    ultron.handle("no")
    assert ultron.handle("press enter").status == "done"


def test_unclear_words_ask_before_enter() -> None:
    ultron, backend = _ultron("notepad.exe")
    assert ultron.handle("press enter", unsure=True).status == "ask"
    assert _did(backend) == []
