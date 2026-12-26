import json
import time
from dataclasses import FrozenInstanceError

import pytest

from ultron.actions import ActionError, ActionType
from ultron.router import DEFAULT_RULES, RouteResult, RuleRouter, main, normalize


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("open chrome", "open chrome"),
        ("Open Chrome.", "open chrome"),
        ("Ｏｐｅｎ  Ｃｈｒｏｍｅ！", "open chrome"),
        ("Ultron, open Chrome please", "open chrome"),
        ("Hey Ultron, could you please open chrome um", "open chrome"),
        ("don't close the tab", "dont close the tab"),
        ("open please app", "open please app"),
        ("please uh", ""),
    ],
)
def test_normalize(raw: str, expected: str) -> None:
    assert normalize(raw) == expected


@pytest.mark.parametrize(
    ("utterance", "expected_dict"),
    [
        ("open chrome", {"action": "open_app", "app": "chrome"}),
        ("Open Chrome.", {"action": "open_app", "app": "chrome"}),
        ("please open chrome", {"action": "open_app", "app": "chrome"}),
        ("Ultron, open Chrome please", {"action": "open_app", "app": "chrome"}),
        ("launch google chrome", {"action": "open_app", "app": "chrome"}),
        ("start chrome", {"action": "open_app", "app": "chrome"}),
        ("open notepad", {"action": "open_app", "app": "notepad"}),
        ("launch calculator", {"action": "open_app", "app": "calculator"}),
        ("open file explorer", {"action": "open_app", "app": "explorer"}),
        ("start explorer", {"action": "open_app", "app": "explorer"}),
        ("open vs code", {"action": "open_app", "app": "vscode"}),
        ("launch vscode", {"action": "open_app", "app": "vscode"}),
        ("open brave", {"action": "open_app", "app": "brave"}),
        ("launch brave", {"action": "open_app", "app": "brave"}),
        ("start brave", {"action": "open_app", "app": "brave"}),
        ("Close the tab!", {"action": "close_tab"}),
        ("close current tab", {"action": "close_tab"}),
        ("open a new tab", {"action": "new_tab"}),
        ("new tab", {"action": "new_tab"}),
        (
            "search youtube for lofi beats",
            {"action": "search_youtube", "query": "lofi beats"},
        ),
        (
            "Play lofi beats on YouTube.",
            {"action": "search_youtube", "query": "lofi beats"},
        ),
        (
            "search youtube for lofi & chill",
            {"action": "search_youtube", "query": "lofi & chill"},
        ),
        (
            "Play AC/DC on YouTube.",
            {"action": "search_youtube", "query": "AC/DC"},
        ),
        (
            "Hey Ultron, please search YouTube for lofi & chill.",
            {"action": "search_youtube", "query": "lofi & chill"},
        ),
        (
            "Play lofi beats on YouTube please",
            {"action": "search_youtube", "query": "lofi beats"},
        ),
        (
            "type Hello, World!",
            {"action": "type_text", "text": "Hello, World!"},
        ),
        (
            "Type meet at 5.",
            {"action": "type_text", "text": "meet at 5"},
        ),
        (
            "type don't forget milk",
            {"action": "type_text", "text": "don't forget milk"},
        ),
        (
            "Hey Ultron, please type Good morning.",
            {"action": "type_text", "text": "Good morning"},
        ),
        (
            "type U.S.A..",
            {"action": "type_text", "text": "U.S.A."},
        ),
    ],
)
def test_route_matches(utterance: str, expected_dict: dict[str, str]) -> None:
    router = RuleRouter()
    result = router.route(utterance)
    assert isinstance(result, RouteResult)
    assert result.action is not None
    assert result.action.to_dict() == expected_dict
    assert result.matched_rule is not None


def test_default_rules_all_valid_and_reachable() -> None:
    router = RuleRouter()
    assert len(DEFAULT_RULES) == 34
    for phrase, expected in DEFAULT_RULES.items():
        result = router.route(phrase)
        assert result.action is not None
        assert result.action.to_dict() == expected
        assert result.matched_rule == phrase


@pytest.mark.parametrize(
    "utterance",
    [
        "open chrome and new tab",
        "close tabs",
        "chrome",
        "opening chrome",
        "reopen chrome",
        "open chromebook",
        "can you maybe open chrome later",
        "youtube",
        "typing hello",
        "search youtube for",
        "play on youtube",
        "type .",
    ],
)
def test_route_no_match_returns_none_action(utterance: str) -> None:
    router = RuleRouter()
    result = router.route(utterance)
    assert result == RouteResult(action=None, matched_rule=None)


@pytest.mark.parametrize(
    "utterance",
    [
        "don't close the tab",
        "please do not open chrome",
        "never mind",
        "cancel",
        "stop",
        "never open chrome",
    ],
)
def test_route_negation_returns_none_action(utterance: str) -> None:
    router = RuleRouter()
    result = router.route(utterance)
    assert result.action is not None
    assert result.action.kind is ActionType.NONE
    assert result.action.args["reason"] == "negation"
    assert result.matched_rule == "negation"


@pytest.mark.parametrize("utterance", ["", "   ", "\t\n", "hey ultron please", "..."])
def test_route_empty_returns_none_action(utterance: str) -> None:
    router = RuleRouter()
    result = router.route(utterance)
    assert result.action is not None
    assert result.action.kind is ActionType.NONE
    assert result.action.args["reason"] == "empty"
    assert result.matched_rule == "empty"


def test_route_result_is_frozen() -> None:
    result = RuleRouter().route("open chrome")
    with pytest.raises(FrozenInstanceError):
        result.matched_rule = "other"  # type: ignore[misc]


@pytest.mark.parametrize(
    "bad_rules",
    [
        {"open chrome": {"action": "format_c_drive"}},
        {"open chrome": {"action": "open_app"}},
        {"please": {"action": "new_tab"}},
    ],
)
def test_bad_rule_raises_at_init(bad_rules: dict[str, dict[str, str]]) -> None:
    with pytest.raises(ActionError):
        RuleRouter(rules=bad_rules)


def test_route_1000_sentences_under_one_second() -> None:
    router = RuleRouter()
    sample = [
        "open chrome",
        "Ultron, open Chrome please",
        "search youtube for lofi beats",
        "type Hello, World!",
        "don't close the tab",
        "can you maybe open chrome later",
        "open a new tab",
        "Close the tab!",
        "Play lofi beats on YouTube.",
        "   ",
    ] * 100
    start = time.perf_counter()
    results = [router.route(text) for text in sample]
    elapsed = time.perf_counter() - start
    assert len(results) == 1000
    assert elapsed < 1.0


def test_cli_outputs_json(capsys: pytest.CaptureFixture[str]) -> None:
    exit_code = main(["open chrome please"])
    assert exit_code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload == {
        "normalized": "open chrome",
        "matched_rule": "open chrome",
        "action": {"action": "open_app", "app": "chrome"},
    }


def test_cli_keyboard_interrupt_prints_stopped(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def raise_interrupt(self: RuleRouter, _text: str) -> RouteResult:
        raise KeyboardInterrupt

    monkeypatch.setattr(RuleRouter, "route", raise_interrupt)
    assert main(["open chrome"]) == 130
    assert capsys.readouterr().out.strip() == "Stopped."
