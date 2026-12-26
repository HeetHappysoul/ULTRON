import pytest

from test_search_here import PAINT, _say
from ultron.apps import AppCatalog, InstalledApp, WindowInfo
from ultron.understand import Understander

ULTRON = Understander(
    ("chrome", "brave"),
    ("youtube",),
    AppCatalog([InstalledApp("Claude", "c!Claude"), InstalledApp("Paint", "Paint!App")]),
)
HERE = {"action": "web_search", "query": "rain sound", "scope": "here"}


@pytest.mark.parametrize(
    "said",
    [
        "Search, Rain sound in search by.",
        "Search rain sound in search box and, And dull.",
        "search for rain sound in the search bar and press enter",
        "search rain sound in the search box",
    ],
)
def test_searching_in_the_search_box(said: str) -> None:
    got = [action.to_dict() for action in ULTRON.understand(said).actions]
    assert [{k: v.lower() for k, v in action.items()} for action in got] == [HERE]


@pytest.mark.parametrize(
    ("said", "status"),
    [("switch back to claude", "ok"), ("go back to Claude", "ok"), ("Switch back to clods.", "ask")],
)
def test_switching_to_an_app(said: str, status: str) -> None:
    meant = ULTRON.understand(said)
    assert (meant.status, [a.to_dict() for a in meant.actions]) == (
        status, [{"action": "switch_app", "app": "Claude"}],
    )


@pytest.mark.parametrize("said", ["go to the market", "switch to the other window", "take me to paint"])
def test_other_uses_of_go_and_switch(said: str) -> None:
    assert "switch_app" not in [str(a.kind) for a in ULTRON.understand(said).actions]


def test_an_open_app_is_shown_and_not_started_again() -> None:
    other = WindowInfo(1, process_id="Other!App")
    text, backend, _time = _say("switch to paint", windows=[other, PAINT], opens_behind=True)
    names = [name for name, _args in backend.calls]
    assert "launch_installed" not in names
    assert ("bring_to_front", (7,)) in backend.calls
    assert "Paint" in text


def test_an_app_that_is_not_running_is_opened() -> None:
    _text, backend, _time = _say("switch to paint", windows=[])
    assert ("launch_installed", ("Paint!App",)) in backend.calls
