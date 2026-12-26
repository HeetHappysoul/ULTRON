import json
from dataclasses import FrozenInstanceError
from typing import Any

import pytest

from ultron.actions import Action, ActionError, ActionType, parse_action, safe_parse


def test_action_type_exact_members() -> None:
    assert [member.value for member in ActionType] == [
        "open_app",
        "close_app",
        "switch_app",
        "new_tab",
        "close_tab",
        "type_text",
        "type_in_box",
        "search_youtube",
        "web_search",
        "open_site",
        "volume",
        "media",
        "scroll",
        "window",
        "edit",
        "click",
        "numbers",
        "navigate",
        "zoom",
        "press_key",
        "screenshot",
        "lock_pc",
        "tell",
        "set_timer",
        "cancel_timer",
        "help",
        "repeat",
        "exit",
        "none",
    ]
    assert len(ActionType) == 29


@pytest.mark.parametrize(
    ("payload", "expected_kind", "expected_dict"),
    [
        (
            {"action": "open_app", "app": "  chrome  "},
            ActionType.OPEN_APP,
            {"action": "open_app", "app": "chrome"},
        ),
        (
            {"action": "new_tab"},
            ActionType.NEW_TAB,
            {"action": "new_tab"},
        ),
        (
            {"action": "close_tab"},
            ActionType.CLOSE_TAB,
            {"action": "close_tab"},
        ),
        (
            {"action": "type_text", "text": "  hello world  "},
            ActionType.TYPE_TEXT,
            {"action": "type_text", "text": "hello world"},
        ),
        (
            {"action": "search_youtube", "query": "  lo-fi beats  "},
            ActionType.SEARCH_YOUTUBE,
            {"action": "search_youtube", "query": "lo-fi beats"},
        ),
        (
            {"action": "none"},
            ActionType.NONE,
            {"action": "none"},
        ),
        (
            {"action": "none", "reason": "  unclear request  "},
            ActionType.NONE,
            {"action": "none", "reason": "unclear request"},
        ),
    ],
)
def test_valid_actions_and_round_trip(
    payload: dict[str, str],
    expected_kind: ActionType,
    expected_dict: dict[str, str],
) -> None:
    from_dict = parse_action(payload)
    assert from_dict.kind is expected_kind
    assert from_dict.to_dict() == expected_dict

    from_json = parse_action(json.dumps(payload))
    assert from_json == from_dict

    round_trip = parse_action(json.dumps(from_dict.to_dict()))
    assert round_trip == from_dict


def test_action_is_frozen_and_args_read_only() -> None:
    action = parse_action({"action": "open_app", "app": "notepad"})
    with pytest.raises(FrozenInstanceError):
        action.kind = ActionType.NONE  # type: ignore[misc]
    with pytest.raises(TypeError):
        action.args["app"] = "calc"  # type: ignore[index]

    direct = Action(kind=ActionType.OPEN_APP, args={"app": "calc"})
    with pytest.raises(TypeError):
        direct.args["app"] = "notepad"  # type: ignore[index]


@pytest.mark.parametrize(
    "bad_input",
    [
        "",
        "{not json",
        "[]",
        "null",
        "123",
        '"hello"',
        [],
        None,
        42,
        {},
        {"app": "chrome"},
        {"action": 123},
        {"action": None},
        {"action": "format_c_drive"},
        {"action": " open_app", "app": "chrome"},
        {"action": "open_app"},
        {"action": "type_text"},
        {"action": "search_youtube"},
        {"action": "new_tab", "url": "https://example.com"},
        {"action": "close_tab", "count": "1"},
        {"action": "open_app", "app": "chrome", "extra": "x"},
        {"action": "none", "extra": "x"},
        {"action": "open_app", "app": 123},
        {"action": "type_text", "text": None},
        {"action": "search_youtube", "query": True},
        {"action": "none", "reason": 99},
        {"action": "open_app", "app": ""},
        {"action": "open_app", "app": "   "},
        {"action": "type_text", "text": "   "},
        {"action": "search_youtube", "query": ""},
        {"action": "open_app", "app": "a" * 65},
        {"action": "type_text", "text": "a" * 501},
        {"action": "search_youtube", "query": "a" * 201},
        {"action": "none", "reason": "a" * 201},
        {"action": "type_text", "text": "hello\nworld"},
        {"action": "type_text", "text": "hello\n"},
        {"action": "type_text", "text": "hello\r"},
        {"action": "type_text", "text": "hello\tworld"},
        {"action": "type_text", "text": "hello\x00"},
        {"action": "type_text", "text": "hello\x7f"},
        {"action": "open_app", "app": "chrome\n"},
        {"action": "search_youtube", "query": "music\x00"},
        {"action": "none", "reason": "bad\nreason"},
    ],
)
def test_parse_action_errors(bad_input: Any) -> None:
    with pytest.raises(ActionError):
        parse_action(bad_input)


def test_action_boundary_lengths_after_strip() -> None:
    assert parse_action({"action": "open_app", "app": f"  {'a' * 64}  "}).args["app"] == "a" * 64
    assert parse_action({"action": "type_text", "text": f" {'b' * 500} "}).args["text"] == "b" * 500
    assert (
        parse_action({"action": "search_youtube", "query": f" {'c' * 200} "}).args["query"]
        == "c" * 200
    )
    assert parse_action({"action": "none", "reason": ""}).args["reason"] == ""
    assert parse_action({"action": "none", "reason": "   "}).args["reason"] == ""
    assert parse_action({"action": "none", "reason": "d" * 200}).args["reason"] == "d" * 200


@pytest.mark.parametrize(
    "garbage",
    [
        "",
        "null",
        "[]",
        '{"action":"format_c_drive"}',
        None,
        123,
        {"action": "a" * 300},
        {"action": "bad\n\x00action"},
        "[" * 100000,
        "a" * 5000,
        "[" * 2000,
    ],
)
def test_safe_parse_returns_none_action_on_garbage(garbage: Any) -> None:
    action = safe_parse(garbage)
    assert action.kind is ActionType.NONE
    assert action.args["reason"].startswith("invalid: ")
    assert len(action.args["reason"]) <= 200
    assert parse_action(action.to_dict()) == action


@pytest.mark.parametrize(
    "oversized_or_deep",
    [
        "[" * 100000,
        "a" * 5000,
        "[" * 2000,
    ],
)
def test_parse_action_rejects_oversized_and_deeply_nested_json(
    oversized_or_deep: str,
) -> None:
    with pytest.raises(ActionError):
        parse_action(oversized_or_deep)
    fallback = safe_parse(oversized_or_deep)
    assert fallback.kind is ActionType.NONE
    assert fallback.args["reason"].startswith("invalid: ")


@pytest.mark.parametrize(
    "payload",
    [
        {"action": "volume", "change": "sideways"},
        {"action": "window", "command": "destroy"},
        {"action": "set_timer", "seconds": "0"},
        {"action": "set_timer", "seconds": "-5"},
        {"action": "set_timer", "seconds": "86401"},
        {"action": "set_timer", "seconds": "\u0665"},
        {"action": "set_timer", "seconds": "1.5"},
        {"action": "lock_pc", "extra": "x"},
    ],
)
def test_new_actions_reject_bad_values(payload: dict[str, str]) -> None:
    with pytest.raises(ActionError):
        parse_action(payload)
