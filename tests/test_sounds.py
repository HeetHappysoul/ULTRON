import pytest

from ultron.apps import AppCatalog, InstalledApp
from ultron.sounds import SOUND_SCORE, sounds_like
from ultron.understand import Understander

CATALOG = AppCatalog(
    InstalledApp(name, name)
    for name in ("Paint", "Obsidian", "Settings", "Camera", "Outlook", "Game Bar", "To Do")
)
ULTRON = Understander(("chrome", "notepad", "calculator", "brave"), ("youtube",), CATALOG)


@pytest.mark.parametrize("heard", ["bain", "been", "pane", "pain", "pink", "bane"])
def test_paint_as_heard_from_an_indian_speaker(heard: str) -> None:
    assert sounds_like(heard, "Paint") >= SOUND_SCORE


@pytest.mark.parametrize(
    ("said", "action"),
    [
        ("Open. Bain,", {"action": "open_app", "app": "Paint"}),
        ("close bain", {"action": "close_app", "app": "Paint"}),
        ("open sitting", {"action": "open_app", "app": "Settings"}),
        ("open calculate her", {"action": "open_app", "app": "calculator"}),
        ("Yeah open pane", {"action": "open_app", "app": "Paint"}),
    ],
)
def test_sound_matches_ask_first(said: str, action: dict[str, str]) -> None:
    meant = ULTRON.understand(said)
    assert (meant.status, [a.to_dict() for a in meant.actions]) == ("ask", [action])


@pytest.mark.parametrize(
    "said",
    ["open the bank", "open a book", "close the door", "open the letter", "open bottle",
     "open the page", "close the deal", "open whatsapp", "bain is a word", "don't open bain"],
)
def test_ordinary_words_do_not_sound_like_apps(said: str) -> None:
    assert ULTRON.understand(said).actions == ()


def test_go_ahead_and_is_only_politeness() -> None:
    meant = ULTRON.understand("Go ahead and close the calculator.")
    assert (meant.status, meant.actions[0].args["app"]) == ("ask", "calculator")


@pytest.mark.parametrize(
    "said",
    ["Close. Go ahead and close the calculator", "Close, close calculator", "Close. Um, close calculator"],
)
def test_a_false_start_never_closes_the_window_in_front(said: str) -> None:
    meant = ULTRON.understand(said)
    assert [a.to_dict() for a in meant.actions] == [{"action": "close_app", "app": "calculator"}]


def test_repeated_verbs_are_not_always_false_starts() -> None:
    both = ULTRON.understand("open notepad and open brave").actions
    assert [a.args["app"] for a in both] == ["notepad", "brave"]
    typed = ULTRON.understand("type type me a letter").actions
    assert typed[0].args["text"] == "type me a letter"
    assert ULTRON.understand("Close. And mute").status != "ok"
