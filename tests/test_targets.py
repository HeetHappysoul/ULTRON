"""Clicking things by name. No real window is touched here."""

import threading
import time
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from fakes import FakeBackend
from ultron.assistant import Assistant
from ultron.config import load_config
from ultron.executor import Executor
from ultron.paint import number_tags
from ultron.targets import (
    Target,
    chosen_number,
    danger,
    danger_of_yes,
    merge_same,
    pick_targets,
    split_role,
)
from ultron.understand import Understander

CONFIG = load_config(Path(__file__).resolve().parents[1] / "config.toml")
LIVE = replace(CONFIG, executor=replace(CONFIG.executor, dry_run=False))


def _thing(name: str, role: str = "button", x: int = 0, y: int = 0) -> Target:
    return Target(name, role, (x, y, x + 80, y + 20))


SIGN_IN = _thing("Sign in")
CREATE = _thing("Create account", "link", x=200)
FILE = _thing("File", "menu", y=100)
SAVE = _thing("Save", x=400)
SAVE_AS = _thing("Save as", x=400, y=60)
DELETE = _thing("Delete", x=600)
SEND = _thing("Send", x=600, y=60)
MORE_1 = _thing("More", x=0, y=200)
MORE_2 = _thing("More", x=0, y=300)
ALL = [SIGN_IN, CREATE, FILE, SAVE, SAVE_AS, DELETE, SEND, MORE_1, MORE_2]


class Desk:
    """An assistant looking at a pretend window."""

    def __init__(self, *, numbers: bool = True, **options: object) -> None:
        options.setdefault("targets", ALL)
        options.setdefault("processes", ["brave.exe"])
        self.backend = FakeBackend(titles=["Page"], **options)
        self.now = 0.0
        self.cancel = threading.Event()
        self.shown: list[list[tuple[int, int, int]]] = []
        self.executor = Executor(
            self.backend, LIVE, self.cancel, sleep=self._sleep, clock=lambda: self.now
        )
        if numbers:
            self.executor.on_numbers = self.shown.append
        self.assistant = Assistant(LIVE, self.executor, clock=lambda: self.now)

    def _sleep(self, seconds: float) -> None:
        self.now += seconds

    def say(self, text: str) -> str:
        return self.assistant.handle(text).text

    @property
    def clicks(self) -> list[tuple[str, str]]:
        return [args for name, args in self.backend.calls if name == "click"]


@pytest.mark.parametrize(
    ("said", "found"),
    [
        ("sign in", [SIGN_IN]),
        ("sign in button", [SIGN_IN]),
        ("signin", [SIGN_IN]),
        ("create account", [CREATE]),
        ("account", [CREATE]),
        ("save", [SAVE]),  # Not "Save as".
        ("save as", [SAVE_AS]),
        ("more", [MORE_1, MORE_2]),
        ("nothing like this", []),
    ],
)
def test_a_name_finds_the_right_thing(said: str, found: list[Target]) -> None:
    assert pick_targets(ALL, said) == (found, bool(found))


def test_a_near_name_is_found_but_not_sure() -> None:
    assert pick_targets([SIGN_IN, FILE], "sine in") == ([SIGN_IN], False)


def test_the_kind_decides_between_equal_names() -> None:
    link, button = _thing("Help", "link", x=300), _thing("Help", "button")
    assert pick_targets([link, button], "help link")[0] == [link]
    assert split_role("search box") == ("search", "box")


def test_my_can_be_part_of_the_name() -> None:
    mine, other = _thing("My folder", "item"), _thing("Downloads", "item", x=300)
    assert pick_targets([mine, other], "my folder") == ([mine], True)
    assert pick_targets([mine, other], "my downloads") == ([other], True)


def test_an_open_menu_comes_first() -> None:
    menu = replace(_thing("Copy", "menu"), in_menu=True)
    assert pick_targets([_thing("Copy", x=300), menu], "copy") == ([menu], True)


def test_two_delete_buttons_are_refused_at_once() -> None:
    desk = Desk(targets=[DELETE, _thing("Delete", "menu")])
    assert "I don't delete" in desk.say("click delete")
    assert desk.shown == []


def test_calculator_keys_are_found_by_digit() -> None:
    assert pick_targets([_thing("Five")], "5")[0] == [_thing("Five")]


def test_one_thing_listed_twice_counts_once() -> None:
    row = Target("Report.pdf 2 MB", "item", (0, 0, 500, 30))
    link = Target("Report.pdf", "link", (10, 5, 90, 25))
    icon = Target("", "area", (12, 6, 20, 20))
    assert merge_same([row, link, icon]) == [link]


@pytest.mark.parametrize(
    ("said", "number"),
    [
        ("two", 2), ("2.", 2), ("click number two", 2), ("the third", None),
        ("twenty one", 21), ("number one", 1), ("twenty", 20), ("to", 2),
        ("two tabs please open", None), ("the two one", 2), ("hello", None),
    ],
)
def test_numbers_in_an_answer(said: str, number: int | None) -> None:
    assert chosen_number(said) == number


@pytest.mark.parametrize(
    ("name", "role", "how", "risk"),
    [
        ("Delete", "button", "", "refuse"),
        ("Delete file", "menu", "", "refuse"),
        ("Move to Trash", "button", "", "refuse"),
        ("Empty Recycle Bin", "menu", "", "refuse"),
        ("Buy now", "button", "", "refuse"),
        ("Buy now", "tab", "", "ask"),
        ("Buy now", "area", "double", "refuse"),
        ("Pay ₹499", "button", "", "refuse"),
        ("Send", "button", "", "ask"),
        ("Sign out", "link", "", "ask"),
        ("Don't save", "button", "", "ask"),
        ("Close", "button", "", "ask"),
        ("", "button", "", "ask"),
        ("setup.exe", "item", "double", "ask"),
        ("How to delete a file in Windows", "link", "", "ask"),
        ("Save", "button", "", ""),
        ("Delete", "item", "right", ""),
        ("Payment settings", "link", "", "ask"),
    ],
)
def test_what_is_dangerous(name: str, role: str, how: str, risk: str) -> None:
    assert danger(_thing(name, role), how) == risk


def test_yes_depends_on_the_question() -> None:
    assert danger_of_yes(["Are you sure you want to permanently delete this?"]) == "refuse"
    assert danger_of_yes(["Update Notepad?"]) == "ask"
    assert danger_of_yes(["delete", *["words"] * 60]) == "ask"  # A page, not a question.


def test_click_by_name() -> None:
    desk = Desk()
    assert desk.say("click the sign in button") == "Should I click Sign in?"
    assert desk.say("yes") == "Clicked sign in button."
    assert desk.say("double click file") == "Double clicked file."
    assert desk.say("right click on save") == "Right clicked save."
    assert desk.clicks == [("Sign in", ""), ("File", "double"), ("Save", "right")]


def test_plain_text_is_the_second_choice() -> None:
    desk = Desk(texts=[_thing("Terms", "text"), _thing("Sign in", "text", x=900)])
    for said in ("click terms", "yes", "click sign in", "yes"):
        desk.say(said)
    assert desk.clicks == [("Terms", ""), ("Sign in", "")]
    assert desk.shown == []


def test_nothing_found_says_so() -> None:
    desk = Desk()
    assert "can't find banana" in desk.say("click banana")
    assert desk.clicks == []


def test_several_things_get_numbers_and_a_number_picks_one() -> None:
    desk = Desk()
    assert desk.assistant.handle("click more").status == "choose"
    assert desk.shown == [[(1, 0, 200), (2, 0, 300)]]
    assert desk.clicks == []
    assert desk.assistant.handle("two").status == "done"
    assert desk.clicks == [("More", "")]
    assert desk.shown[-1] == []


def test_ordinals_pick_without_numbers() -> None:
    desk = Desk()
    desk.say("click the second more")
    assert desk.clicks == [("More", "")]
    assert desk.shown == []


def test_show_numbers_labels_everything() -> None:
    desk = Desk()
    assert desk.assistant.handle("show numbers").status == "choose"
    assert len(desk.shown[0]) == len(ALL)
    assert "no such number" in desk.say("click 50")
    desk.say("hide numbers")
    assert desk.shown[-1] == []
    assert desk.assistant.handle("two").status == "unknown"


def test_a_number_is_only_a_command_while_numbers_are_shown() -> None:
    desk = Desk()
    desk.say("show numbers")
    assert desk.assistant.is_called("three")
    assert not desk.assistant.is_called("we met three times")
    desk.now += 21
    assert not desk.assistant.is_called("three")
    desk.say("three")
    assert desk.clicks == []


def test_another_window_makes_the_numbers_useless() -> None:
    desk = Desk(window_ids=[1, 2])
    desk.say("show numbers")
    desk.backend.switch_window()
    assert "screen changed" in desk.say("one")
    assert desk.clicks == []


def test_without_the_bar_names_are_listed() -> None:
    desk = Desk(numbers=False, targets=[_thing("Save copy"), _thing("Save all", x=300)])
    assert "Save copy, Save all" in desk.say("click save")
    assert desk.clicks == []


@pytest.mark.parametrize("said", ["click delete", "press the delete button", "double click delete"])
def test_delete_is_never_clicked(said: str) -> None:
    desk = Desk()
    assert "I don't delete" in desk.say(said)
    desk.say("yes")
    assert desk.clicks == []


def test_delete_is_not_clicked_by_number_either() -> None:
    desk = Desk(targets=[DELETE, SAVE])
    desk.say("show numbers")
    assert "I don't delete" in desk.say("two")
    assert desk.clicks == []


def test_send_waits_for_yes() -> None:
    desk = Desk()
    assert desk.say("click send") == "Should I click Send?"
    assert desk.clicks == []
    desk.say("no")
    desk.say("yes")
    assert desk.clicks == []
    desk.say("click send")
    desk.say("yes")
    assert desk.clicks == [("Send", "")]


def test_a_near_name_waits_for_yes() -> None:
    desk = Desk(targets=[SIGN_IN])
    assert desk.say("click sine in") == "Should I click Sign in?"
    desk.say("click sine in")  # Saying it again also means yes.
    assert desk.clicks == [("Sign in", "")]


def test_the_rest_of_the_sentence_waits_too() -> None:
    desk = Desk()
    desk.say("click send and click save")
    assert desk.clicks == []
    desk.say("yes")
    assert desk.clicks == [("Send", ""), ("Save", "")]


@pytest.mark.parametrize("role", ["button", "link", "area", "item"])
def test_yes_in_a_delete_question_is_refused(role: str) -> None:
    question = _thing("Permanently delete this file?", "text")
    desk = Desk(targets=[_thing("Yes", role)], texts=[question])
    assert "I don't delete" in desk.say("click yes")
    assert desk.clicks == []


def test_enter_does_not_press_delete() -> None:
    desk = Desk(focused=DELETE)
    assert "I don't delete" in desk.say("press enter")
    assert "I don't delete" in desk.say("press space")
    assert ("hotkey", ("enter",)) not in desk.backend.calls
    desk = Desk(focused=SAVE)
    desk.say("press enter")
    assert ("hotkey", ("enter",)) in desk.backend.calls


def test_a_changed_window_after_the_question_stops_the_click() -> None:
    desk = Desk(window_ids=[1, 2])
    desk.say("click send")
    desk.backend.switch_window()
    assert "screen changed" in desk.say("yes")
    assert desk.clicks == []


def test_terminals_are_left_alone() -> None:
    desk = Desk(processes=["cmd.exe"])
    assert "terminals" in desk.say("click close")
    assert "terminals" in desk.say("show numbers")
    assert desk.clicks == []


def test_esc_stops_a_click_and_takes_the_numbers_away() -> None:
    desk = Desk()
    desk.say("show numbers")
    desk.assistant.put_away()
    assert desk.shown[-1] == []
    desk.cancel.set()
    assert desk.say("click save") == "Stopped."
    assert desk.clicks == []


def test_a_covered_button_is_reported() -> None:
    desk = Desk(click_problem="something is in the way")
    assert "covering" in desk.say("click save")


@pytest.mark.parametrize(
    ("said", "keys"),
    [
        ("go back", ("alt", "left")),
        ("refresh the page", ("f5",)),
        ("next tab", ("ctrl", "tab")),
        ("zoom in", ("ctrl", "=")),
        ("scroll to the top", ("ctrl", "home")),
        ("scroll all the way down", ("ctrl", "end")),
        ("press escape", ("esc",)),
    ],
)
def test_new_keys(said: str, keys: tuple[str, ...]) -> None:
    desk = Desk()
    desk.say(said)
    assert [args for name, args in desk.backend.calls if name == "hotkey"] == [keys]


@pytest.mark.parametrize(
    ("said", "side"),
    [
        ("move this window to the right", "right"),
        ("snap the window to the left side", "left"),
        ("put it on the right half of the screen", "right"),
    ],
)
def test_snapping(said: str, side: str) -> None:
    desk = Desk()
    desk.say(said)
    assert ("window", (side,)) in desk.backend.calls


def test_a_key_can_be_repeated() -> None:
    desk = Desk()
    desk.say("press down three times")
    assert desk.backend.calls.count(("hotkey", ("down",))) == 3


def test_going_back_needs_a_browser_or_file_explorer() -> None:
    assert "browser" in Desk(processes=["notepad.exe"]).say("go back")
    assert "Done" in Desk(processes=["explorer.exe"]).say("go back")


@pytest.mark.parametrize(
    "said",
    [
        "don't click send",
        "click save, no wait",
        "choose a good name for my project",
        "the button is broken",
        "that joke did not click with me",
        "press conferences are boring to watch",
        "back in the day we played cricket",
        "I will go back home",
        "move on with your life",
    ],
)
def test_ordinary_talk_clicks_nothing(said: str) -> None:
    understood = Understander.from_config(CONFIG).understand(said)
    assert understood.status not in ("ok", "ask"), understood


def test_number_tags_are_drawn_where_they_belong() -> None:
    ink = np.ones((14, 8), dtype=np.float32)
    picture, x, y = number_tags([(1, 50, 40), (2, 300, 90)], {1: ink, 2: ink}, 1.0)
    assert (x, y) == (50, 40)
    assert picture.shape[1] == 300 - 50 + 18
    assert picture[8, 9, 3] > 230 and picture[55, 255, 3] > 230
    assert picture[30, 100].tolist() == [0, 0, 0, 0]


def test_not_found_is_said_quickly_when_nothing_is_loading() -> None:
    desk = Desk(processes=["notepad.exe"])
    desk.say("click banana")
    assert desk.now < 0.6


def test_a_page_that_just_opened_gets_more_time() -> None:
    desk = Desk(processes=["notepad.exe"], targets=[FILE])
    desk.say("click file")
    started, things = desk.now, desk.backend.targets

    def _later(*, words: bool = False) -> list[Target]:
        return things(words=words) + ([SAVE] if desk.now - started > 1.5 and not words else [])

    desk.backend.targets = _later
    assert desk.say("click save") == "Clicked save."


def test_a_browser_gets_time_to_wake_up_once() -> None:
    desk = Desk(targets=[FILE])
    desk.say("click banana")
    first = desk.now
    desk.say("click banana")
    assert 1.5 < first < 2.5
    assert desk.now - first < 0.6


def test_the_look_taken_while_talking_is_used_once() -> None:
    desk = Desk()
    desk.assistant.look_ahead()
    desk.backend.things = []
    assert desk.say("click sign in") == "Should I click Sign in?"
    desk.say("no")
    assert "can't find" in desk.say("click sign in")


def test_an_old_look_or_another_window_is_not_used() -> None:
    desk = Desk(window_ids=[1, 2])
    desk.assistant.look_ahead()
    desk.backend.things = []
    desk.backend.switch_window()
    assert "can't find" in desk.say("click sign in")
    desk.backend.things = ALL
    desk.assistant.look_ahead()
    desk.backend.things = []
    desk.now += 11
    assert "can't find" in desk.say("click sign in")


def test_looking_ahead_never_breaks_anything() -> None:
    desk = Desk()

    def _frozen(*, words: bool = False) -> list[Target]:
        raise RuntimeError("window is frozen")

    desk.backend.targets = _frozen
    desk.assistant.look_ahead()
    assert "stopped responding" in desk.say("click sign in")


def test_merging_many_things_is_quick() -> None:
    many = [_thing(f"row {n}", "link", x=n % 40 * 90, y=n // 40 * 25) for n in range(2000)]
    started = time.perf_counter()
    assert len(merge_same(many)) == 2000
    assert time.perf_counter() - started < 1.5
