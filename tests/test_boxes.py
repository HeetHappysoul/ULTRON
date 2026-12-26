import threading
from dataclasses import replace
from pathlib import Path

import pytest

from fakes import FakeBackend
from ultron.assistant import Assistant
from ultron.boxes import TextBox, contains_text, pick_boxes
from ultron.config import load_config
from ultron.executor import Executor
from ultron.understand import Understander

ROOT = Path(__file__).resolve().parents[1]
CONFIG = load_config(ROOT / "config.toml")

ADDRESS = TextBox(0, "Address and search bar", "Search or type a URL", is_address=True)
SEARCH = TextBox(1, "Search")
MESSAGE = TextBox(2, "Type a message")
EMAIL = TextBox(3, "Email or phone")
PASSWORD = TextBox(4, "Password", is_password=True)
FILE = TextBox(5, "Go to file", "Find files by name")


@pytest.fixture(scope="module")
def ultron() -> Understander:
    return Understander.from_config(CONFIG)


@pytest.mark.parametrize(
    ("said", "text", "box"),
    [
        ("type hello in the search box", "hello", "search"),
        ("Type Cats and Dogs into the search bar.", "Cats and Dogs", "search"),
        ("enter mumbai in the city field", "mumbai", "city"),
        ("in the search box type lofi music", "lofi music", "search"),
        ("type I left it in the box in the search field", "I left it in the box", "search"),
        ("hey ultron type hello in the input tab", "hello", None),
        ("type hello in the text box", "hello", None),
        ("type cats and dogs in the search box please", "cats and dogs", "search"),
        ("Right see you soon in the message box", "see you soon", "message"),
    ],
)
def test_naming_a_box(ultron: Understander, said: str, text: str, box: str | None) -> None:
    meant = ultron.understand(said)
    expected = {"action": "type_in_box", "text": text} | ({"box": box} if box else {})
    assert (meant.status, [a.to_dict() for a in meant.actions]) == ("ok", [expected])


def test_ordinary_typing_is_still_word_for_word(ultron: Understander) -> None:
    for text in ("see you in the office", "we live in the city", "salt and pepper"):
        action = ultron.understand(f"type {text}").actions[0]
        assert action.to_dict() == {"action": "type_text", "text": text}


@pytest.mark.parametrize(
    "said",
    [
        "don't type hello in the search box",
        "type hello in the search box, never mind",
        "type hello in the search box, actually no, leave it",
        "put it in the box",
        "I put the keys in the box",
    ],
)
def test_sentences_that_type_nothing(ultron: Understander, said: str) -> None:
    assert ultron.understand(said).actions == ()


def test_enter_is_pressed_only_when_asked(ultron: Understander) -> None:
    kinds = [str(a.kind) for a in ultron.understand(
        "type good morning in the message box and press enter").actions]
    assert kinds == ["type_in_box", "edit"]


@pytest.mark.parametrize(
    ("boxes", "said", "found"),
    [
        ([ADDRESS, SEARCH], "search", [SEARCH]),
        ([ADDRESS, FILE], "search", [ADDRESS]),
        ([ADDRESS, SEARCH], "address", [ADDRESS]),
        ([ADDRESS, MESSAGE], "message", [MESSAGE]),
        ([EMAIL, PASSWORD], "e mail", []),
        ([EMAIL, PASSWORD], "email", [EMAIL]),
        ([FILE, MESSAGE], "files", [FILE]),
        ([SEARCH, MESSAGE], "serch", [SEARCH]),
        ([ADDRESS, SEARCH], "city", []),
        ([ADDRESS, SEARCH], "", [SEARCH]),
        ([SEARCH, MESSAGE], "", [SEARCH, MESSAGE]),
        ([SEARCH, replace(MESSAGE, focused=True)], "", [replace(MESSAGE, focused=True)]),
        ([], "search", []),
    ],
)
def test_picking_a_box(boxes: list[TextBox], said: str, found: list[TextBox]) -> None:
    assert pick_boxes(boxes, said) == found


def test_contains_text_ignores_spacing_but_not_capitals() -> None:
    """Ignoring capitals hid the Caps Lock fault: "MUMBAI" passed for "mumbai"."""
    assert contains_text("Say\u00a0 Hello  World", "Hello World")
    assert not contains_text("HELLO WORLD", "hello world")
    assert not contains_text("ello ddddd", "hello world")
    assert not contains_text("hello", "hello world")


def _say(said: str, *, live: bool = True, process: str = "brave.exe", **options: object
         ) -> tuple[str, FakeBackend]:
    backend = FakeBackend(titles=["Page"], processes=[process], **options)
    config = replace(CONFIG, executor=replace(CONFIG.executor, dry_run=not live))
    now = [0.0]

    def _sleep(seconds: float) -> None:
        now[0] += seconds

    executor = Executor(
        backend, config, threading.Event(), sleep=_sleep, clock=lambda: now[0]
    )
    return Assistant(config, executor, clock=lambda: now[0]).handle(said).text, backend


def _keys(backend: FakeBackend) -> list[tuple[str, tuple]]:
    return [call for call in backend.calls if not call[0].startswith("foreground")]


def test_types_into_the_right_box_and_checks_it() -> None:
    text, backend = _say("type lofi music in the search box", boxes=[ADDRESS, SEARCH, MESSAGE])
    assert text == "Typed lofi music in the search box."
    assert _keys(backend) == [
        ("focus_box", (1,)), ("hotkey", ("ctrl", "a")), ("type_text", ("lofi music",)),
    ]


def test_a_new_address_replaces_the_old_one() -> None:
    _text, backend = _say("type github.com in the address bar", boxes=[ADDRESS, SEARCH])
    assert ("hotkey", ("ctrl", "a")) in backend.calls


def test_cursor_is_left_alone_in_a_box_already_in_use() -> None:
    _text, backend = _say("type hi in the box", boxes=[replace(MESSAGE, focused=True)])
    assert _keys(backend) == [("type_text", ("hi",))]


@pytest.mark.parametrize(
    ("said", "options", "reply"),
    [
        ("type hi in the city box", {"boxes": [SEARCH]}, "I can't find a city box"),
        ("type hi in the box", {"boxes": [SEARCH, MESSAGE]}, "Search, Type a message"),
        ("type hi in the password box", {"boxes": [EMAIL, PASSWORD]}, "password boxes"),
        ("type hi in the search box", {"boxes": [SEARCH], "process": "cmd.exe"}, "terminals"),
    ],
)
def test_types_nothing_when_unsure_or_unsafe(said: str, options: dict, reply: str) -> None:
    text, backend = _say(said, **options)
    assert reply in text
    assert _keys(backend) == []


def test_stops_when_another_window_takes_over() -> None:
    text, backend = _say(
        "type a long sentence with many words in the search box",
        boxes=[SEARCH], window_ids=[1, 1, 2],
    )
    assert "Another window" in text
    assert [args for name, args in backend.calls if name == "type_text"] == [
        ("a long sentence ",)
    ]


def test_enter_is_not_pressed_if_the_text_did_not_arrive() -> None:
    text, backend = _say(
        "type hello in the message box and press enter", boxes=[MESSAGE], lose_text=True
    )
    assert "doesn't look right" in text
    assert ("hotkey", ("enter",)) not in backend.calls


def test_practice_mode_never_reads_the_window() -> None:
    text, backend = _say("type hello in the search box", live=False, boxes=[SEARCH])
    assert text == "Practice mode. I would type hello in the search box."
    assert backend.calls == []


def test_enter_is_never_offered_as_a_guess(ultron: Understander) -> None:
    assert ultron.understand("say hello to everyone and press enter").actions == ()
    polite = ultron.understand("type hi in the search box and press enter please").actions
    assert [str(action.kind) for action in polite] == ["type_in_box", "edit"]


def test_other_boxes_keep_what_is_already_there() -> None:
    _text, backend = _say("type hi in the message box", boxes=[MESSAGE])
    assert ("hotkey", ("ctrl", "end")) in backend.calls


def test_waits_for_the_page_before_using_the_address_bar(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Found live: a new page showed only "Address and search bar" at first."""
    looks = [0]

    def _boxes(_self: FakeBackend) -> list[TextBox]:
        looks[0] += 1
        return [ADDRESS] if looks[0] < 5 else [ADDRESS, SEARCH]

    monkeypatch.setattr(FakeBackend, "text_boxes", _boxes)
    _text, backend = _say("type hi in the search box")
    assert ("focus_box", (SEARCH.key,)) in backend.calls


def test_address_bar_is_used_when_the_page_has_no_search_box() -> None:
    text, backend = _say("type hi in the search box", boxes=[ADDRESS])
    assert text.startswith("Typed")
    assert ("focus_box", (ADDRESS.key,)) in backend.calls


def test_a_second_search_replaces_the_first() -> None:
    _text, backend = _say("type hi in the search box", boxes=[replace(SEARCH, focused=True)])
    assert _keys(backend)[0] == ("hotkey", ("ctrl", "a"))
