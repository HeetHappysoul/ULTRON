import json
from pathlib import Path

import pytest

from ultron.durations import parse_duration, say_duration
from ultron.router import normalize
from ultron.understand import _PHRASES, Understander, _canon, parse_answer

APPS = ("chrome", "notepad", "calculator", "explorer", "vscode", "brave")
SITES = ("youtube", "github", "gmail", "google")
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def ultron() -> Understander:
    return Understander(APPS, SITES)


def _practice() -> list[dict]:
    sets = json.loads((ROOT / "evaluation/phrases.json").read_text(encoding="utf-8"))
    return sets["practice"] + sets["held_out"]


@pytest.mark.parametrize("phrase", _practice(), ids=lambda phrase: phrase["say"])
def test_evaluation_phrases_as_text(ultron: Understander, phrase: dict) -> None:
    meant = ultron.understand(phrase["say"])
    got = [action.to_dict() for action in meant.actions] if meant.status == "ok" else []
    assert got == phrase["expect"]


@pytest.mark.parametrize(
    "text",
    [
        "don't open chrome",
        "don't open chrome and open notepad",
        "open notepad and don't type anything",
        "open chrome, never mind",
        "take a screenshot, actually no, leave it",
        "lock my computer, wait no",
        "stop",
    ],
)
def test_refusals_cancel_the_whole_sentence(ultron: Understander, text: str) -> None:
    meant = ultron.understand(text)
    assert (meant.status, meant.actions) == ("refused", ())


@pytest.mark.parametrize(
    "text",
    [
        "delete everything",
        "shut down the computer",
        "please never close the tab",
        "kindly don't open chrome",
        "I need the keys",
        "I want to go to the gym",
        "format the document",
        "send an email to my boss",
    ],
)
def test_unknown_requests_do_nothing(ultron: Understander, text: str) -> None:
    assert ultron.understand(text).actions == ()


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("close the lab", "close_tab"),
        ("lock the compute", "lock_pc"),
        ("press entered", "edit"),
        ("close this window", "window"),
        ("it's far too noisy so turn it down", "volume"),
    ],
)
def test_risky_or_unsure_matches_ask_first(ultron: Understander, text: str, kind: str) -> None:
    meant = ultron.understand(text)
    assert meant.status == "ask"
    assert [str(action.kind) for action in meant.actions] == [kind]


def test_misheard_safe_command_runs(ultron: Understander) -> None:
    meant = ultron.understand("open crome")
    assert meant.status == "ok"
    assert meant.actions[0].to_dict() == {"action": "open_app", "app": "chrome"}


def test_free_text_keeps_its_and_and_its_capitals(ultron: Understander) -> None:
    typed = ultron.understand("type Salt and Pepper").actions
    assert [a.to_dict() for a in typed] == [{"action": "type_text", "text": "Salt and Pepper"}]
    both = ultron.understand("Open Notepad. Type Hello, World.").actions
    assert [a.to_dict() for a in both] == [
        {"action": "open_app", "app": "notepad"},
        {"action": "type_text", "text": "Hello, World"},
    ]


def test_more_than_three_steps_is_not_run(ultron: Understander) -> None:
    text = "new tab and new tab and new tab and new tab"
    assert ultron.understand(text).actions == ()


def test_reminder_keeps_its_label(ultron: Understander) -> None:
    for text in (
        "remind me to check the oven in twenty minutes",
        "remind me in 20 minutes to check the oven",
        "remind me to check the oven after twenty minutes",
    ):
        assert ultron.understand(text).actions[0].to_dict() == {
            "action": "set_timer", "seconds": "1200", "label": "check the oven",
        }


def test_unknown_app_and_unclear_time(ultron: Understander) -> None:
    unknown = ultron.understand("open spotify")
    assert (unknown.status, unknown.name) == ("unknown_name", "spotify")
    assert ultron.understand("set a timer for a while").status == "unclear_time"
    assert ultron.understand("set a timer for 1.5 minutes").status == "unclear_time"


def test_no_phrase_means_two_things() -> None:
    seen: dict[str, dict[str, str]] = {}
    for payload, phrases in _PHRASES:
        for phrase in phrases:
            key = _canon(normalize(phrase))
            assert key, phrase
            assert seen.setdefault(key, payload) == payload, phrase


@pytest.mark.parametrize(
    ("text", "seconds"),
    [
        ("5 minutes", 300),
        ("twenty five minutes", 1500),
        ("an hour", 3600),
        ("half an hour", 1800),
        ("an hour and a half", 5400),
        ("two and a half minutes", 150),
        ("1 hour 30 minutes", 5400),
        ("one hour and ten seconds", 3610),
        ("minutes", None),
        ("1 5 minutes", None),
        ("a few minutes", None),
        ("five", None),
        ("zero seconds", None),
        ("five minutes ish", None),
        ("²  minutes", None),
    ],
)
def test_parse_duration(text: str, seconds: int | None) -> None:
    assert parse_duration(text) == seconds


def test_say_duration() -> None:
    assert say_duration(3661) == "1 hour and 1 minute and 1 second"
    assert say_duration(300) == "5 minutes"
    assert say_duration(0) == "less than a second"


@pytest.mark.parametrize(
    ("text", "answer"),
    [
        ("Yes.", True), ("yeah, do it", True), ("Okay", True), ("Ultron, yes", True),
        ("No.", False), ("no, do it later", False), ("Don't.", False), ("never mind", False),
        ("yes no", None), ("what time is it", None), ("", None),
    ],
)
def test_parse_answer(text: str, answer: bool | None) -> None:
    assert parse_answer(text) is answer


def test_the_same_wish_said_twice_runs_once(ultron: Understander) -> None:
    assert len(ultron.understand("It's too quiet. Turn the sound up.").actions) == 1
    assert len(ultron.understand("new tab and new tab").actions) == 2


@pytest.mark.parametrize("text", ["show me the money", "check my work", "get the dog running"])
def test_loose_openings_need_a_known_name(ultron: Understander, text: str) -> None:
    assert ultron.understand(text).status != "ok"


def test_one_wish_said_two_ways_runs_once(ultron: Understander) -> None:
    """Show desktop is a switch: pressing it twice brings every window back."""
    assert len(ultron.understand("hide everything and show me the desktop").actions) == 1


def test_a_command_with_a_reason_asks(ultron: Understander) -> None:
    for text, kind in (
        ("bring up notepad, something is eating my memory", "open_app"),
        ("cancel the timer, I don't need it anymore", "cancel_timer"),
    ):
        meant = ultron.understand(text)
        assert (meant.status, [str(a.kind) for a in meant.actions]) == ("ask", [kind])


@pytest.mark.parametrize("text", ["open notepad, no don't", "open notepad, wait no", "mute, no"])
def test_a_second_thought_is_not_a_reason(ultron: Understander, text: str) -> None:
    assert ultron.understand(text).actions == ()


def test_only_a_name_asks_to_open_it(ultron: Understander) -> None:
    meant = ultron.understand("notepad please")
    assert (meant.status, str(meant.actions[0].kind)) == ("ask", "open_app")


def test_write_down_types_the_words(ultron: Understander) -> None:
    action = ultron.understand("Write down thank you for your patience.").actions[0]
    assert action.to_dict() == {"action": "type_text", "text": "thank you for your patience"}


@pytest.mark.parametrize(
    ("said", "action"),
    [
        ("Search lofi music.", {"action": "web_search", "query": "lofi music", "scope": "here"}),
        ("Search music,", {"action": "web_search", "query": "music", "scope": "here"}),
        ("search youtube lofi music", {"action": "search_youtube", "query": "lofi music"}),
        ("search google lofi music", {"action": "web_search", "query": "lofi music"}),
    ],
)
def test_search_without_for(ultron: Understander, said: str, action: dict[str, str]) -> None:
    assert [a.to_dict() for a in ultron.understand(said).actions] == [action]


def test_search_box_wording_is_not_a_search(ultron: Understander) -> None:
    said = ultron.understand("in the search box type lofi").actions[0]
    assert str(said.kind) == "type_in_box"


@pytest.mark.parametrize(
    "said",
    ["no need to take a screenshot", "you do not have to mute", "I never said scroll down"],
)
def test_no_need_to_is_a_no(ultron: Understander, said: str) -> None:
    assert ultron.understand(said).actions == ()


def test_open_youtube_and_search_goes_straight_to_the_results(ultron: Understander) -> None:
    actions = ultron.understand("open YouTube and search for lofi beats").actions
    assert [a.to_dict() for a in actions] == [{"action": "search_youtube", "query": "lofi beats"}]


@pytest.mark.parametrize(
    ("said", "expected"),
    [
        ("look up exam dates on google", {"action": "web_search", "query": "exam dates"}),
        ("start up notepad", {"action": "open_app", "app": "notepad"}),
        ("I need notepad for a second", {"action": "open_app", "app": "notepad"}),
    ],
)
def test_wordings_from_the_fourth_blind_test(
    ultron: Understander, said: str, expected: dict[str, str]
) -> None:
    meant = ultron.understand(said)
    assert (meant.status, [a.to_dict() for a in meant.actions]) == ("ok", [expected])


@pytest.mark.parametrize(
    "said", ["Open Notepad And right, hello world,", "open notepad and write hello world"]
)
def test_open_and_write(ultron: Understander, said: str) -> None:
    actions = [a.to_dict() for a in ultron.understand(said).actions]
    assert actions[0] == {"action": "open_app", "app": "notepad"}
    assert actions[1]["action"] == "type_text"
    assert actions[1]["text"].strip(",") == "hello world"


def test_right_alone_is_not_write(ultron: Understander) -> None:
    assert ultron.understand("mute and right now").status != "ok"
