import json
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from types import MappingProxyType
from typing import Any


class ActionType(StrEnum):
    """Supported Ultron command types."""

    OPEN_APP = "open_app"
    CLOSE_APP = "close_app"
    SWITCH_APP = "switch_app"
    NEW_TAB = "new_tab"
    CLOSE_TAB = "close_tab"
    TYPE_TEXT = "type_text"
    TYPE_IN_BOX = "type_in_box"
    SEARCH_YOUTUBE = "search_youtube"
    WEB_SEARCH = "web_search"
    OPEN_SITE = "open_site"
    VOLUME = "volume"
    MEDIA = "media"
    SCROLL = "scroll"
    WINDOW = "window"
    EDIT = "edit"
    CLICK = "click"
    NUMBERS = "numbers"
    NAVIGATE = "navigate"
    ZOOM = "zoom"
    PRESS_KEY = "press_key"
    SCREENSHOT = "screenshot"
    LOCK_PC = "lock_pc"
    TELL = "tell"
    SET_TIMER = "set_timer"
    CANCEL_TIMER = "cancel_timer"
    HELP = "help"
    REPEAT = "repeat"
    EXIT = "exit"
    NONE = "none"


# Answered by the assistant itself. These never reach the Windows backend.
ASSISTANT_KINDS: frozenset[ActionType] = frozenset(
    {
        ActionType.TELL,
        ActionType.SET_TIMER,
        ActionType.CANCEL_TIMER,
        ActionType.HELP,
        ActionType.REPEAT,
        ActionType.EXIT,
    }
)

MAX_TIMER_SECONDS = 24 * 60 * 60


class ActionError(Exception):
    """Raised when an action payload fails parsing or validation."""


@dataclass(frozen=True)
class _ArgSpec:
    name: str
    required: bool
    min_len: int = 1
    max_len: int = 64
    choices: tuple[str, ...] = ()
    max_int: int | None = None


_ACTION_SPECS: dict[ActionType, tuple[_ArgSpec, ...]] = {
    ActionType.OPEN_APP: (_ArgSpec("app", required=True, min_len=1, max_len=64),),
    ActionType.SWITCH_APP: (_ArgSpec("app", required=True, min_len=1, max_len=64),),
    ActionType.CLOSE_APP: (_ArgSpec("app", required=True, min_len=1, max_len=64),),
    ActionType.NEW_TAB: (),
    ActionType.CLOSE_TAB: (),
    ActionType.TYPE_TEXT: (
        _ArgSpec("text", required=True, min_len=1, max_len=500),
        _ArgSpec("app", required=False, max_len=64),
    ),
    ActionType.TYPE_IN_BOX: (
        _ArgSpec("text", required=True, min_len=1, max_len=500),
        _ArgSpec("box", required=False, max_len=64),
    ),
    ActionType.SEARCH_YOUTUBE: (_ArgSpec("query", required=True, min_len=1, max_len=200),),
    ActionType.WEB_SEARCH: (
        _ArgSpec("query", required=True, max_len=200),
        # "here": no place was named, so search the site that is open, if it has one.
        _ArgSpec("scope", required=False, choices=("here",)),
    ),
    ActionType.OPEN_SITE: (_ArgSpec("site", required=True),),
    ActionType.VOLUME: (
        _ArgSpec("change", required=True, choices=("up", "down", "mute")),
    ),
    ActionType.MEDIA: (
        _ArgSpec(
            "control",
            required=True,
            choices=("play_pause", "stop", "next", "previous"),
        ),
    ),
    ActionType.SCROLL: (_ArgSpec("direction", required=True, choices=("up", "down", "top", "bottom")),),
    ActionType.WINDOW: (
        _ArgSpec(
            "command",
            required=True,
            choices=(
                "minimize", "maximize", "close", "switch", "show_desktop", "left", "right",
            ),
        ),
    ),
    ActionType.EDIT: (
        _ArgSpec(
            "command",
            required=True,
            choices=("copy", "paste", "undo", "redo", "select_all", "save", "enter"),
        ),
        _ArgSpec("sure", required=False, choices=("yes",)),  # As for a click.
    ),
    ActionType.CLICK: (
        _ArgSpec("target", required=True, max_len=80),
        _ArgSpec("how", required=False, choices=("double", "right")),
        _ArgSpec("nth", required=False, max_int=20),  # "The second link".
        # Only the assistant adds this, after the user said yes to exactly this click.
        _ArgSpec("sure", required=False, choices=("yes",)),
    ),
    ActionType.NUMBERS: (_ArgSpec("command", required=True, choices=("show", "hide")),),
    ActionType.NAVIGATE: (
        _ArgSpec(
            "where",
            required=True,
            choices=("back", "forward", "refresh", "next_tab", "previous_tab", "reopen_tab"),
        ),
    ),
    ActionType.ZOOM: (_ArgSpec("change", required=True, choices=("in", "out", "reset")),),
    ActionType.PRESS_KEY: (
        _ArgSpec(
            "key",
            required=True,
            choices=("esc", "tab", "space", "up", "down", "left", "right", "home", "end"),
        ),
        _ArgSpec("times", required=False, max_int=20),
        _ArgSpec("sure", required=False, choices=("yes",)),
    ),
    ActionType.SCREENSHOT: (),
    ActionType.LOCK_PC: (),
    ActionType.TELL: (
        _ArgSpec("topic", required=True, choices=("time", "date", "battery", "timer")),
    ),
    ActionType.SET_TIMER: (
        _ArgSpec("seconds", required=True, max_int=MAX_TIMER_SECONDS),
        _ArgSpec("label", required=False, max_len=100),
    ),
    ActionType.CANCEL_TIMER: (),
    ActionType.HELP: (),
    ActionType.REPEAT: (),
    ActionType.EXIT: (),
    ActionType.NONE: (_ArgSpec("reason", required=False, min_len=0, max_len=200),),
}

_NONE_REASON_MAX_LEN = 200
_MAX_JSON_PAYLOAD_CHARS = 4096


def _has_control_chars(value: str) -> bool:
    return any(unicodedata.category(ch) in {"Cc", "Zl", "Zp"} for ch in value)


def _validate_arg(spec: _ArgSpec, raw_value: Any) -> str:
    if not isinstance(raw_value, str):
        raise ActionError(
            f"Argument '{spec.name}' must be str, got {type(raw_value).__name__}"
        )
    if _has_control_chars(raw_value):
        raise ActionError(
            f"Argument '{spec.name}' must not contain newlines or control characters"
        )
    cleaned = raw_value.strip()
    if len(cleaned) < spec.min_len:
        raise ActionError(
            f"Argument '{spec.name}' must be at least {spec.min_len} character(s)"
        )
    if len(cleaned) > spec.max_len:
        raise ActionError(
            f"Argument '{spec.name}' exceeds max length of {spec.max_len} characters"
        )
    if spec.choices and cleaned not in spec.choices:
        raise ActionError(
            f"Argument '{spec.name}' must be one of: {', '.join(spec.choices)}"
        )
    if spec.max_int is not None and not (
        cleaned.isascii() and cleaned.isdigit() and 1 <= int(cleaned) <= spec.max_int
    ):
        raise ActionError(
            f"Argument '{spec.name}' must be a whole number from 1 to {spec.max_int}"
        )
    return cleaned


@dataclass(frozen=True)
class Action:
    """Validated, immutable Ultron action order form."""

    kind: ActionType
    args: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        if not isinstance(self.args, MappingProxyType):
            object.__setattr__(self, "args", MappingProxyType(dict(self.args)))

    def to_dict(self) -> dict[str, str]:
        """Serialize the action to a flat JSON-ready dict."""
        result: dict[str, str] = {"action": str(self.kind)}
        result.update(self.args)
        return result


def parse_action(data: dict[str, Any] | str) -> Action:
    """Parse and strictly validate an action from a dict or JSON string."""
    if isinstance(data, str):
        if len(data) > _MAX_JSON_PAYLOAD_CHARS:
            raise ActionError("payload too large")
        try:
            payload = json.loads(data)
        except json.JSONDecodeError as exc:
            raise ActionError(f"Invalid JSON: {exc.msg}") from exc
        except RecursionError as exc:
            raise ActionError("Invalid JSON: nesting too deep") from exc
    else:
        payload = data

    if not isinstance(payload, dict):
        raise ActionError("Action payload must be a JSON object")

    if "action" not in payload:
        raise ActionError("Missing required field 'action'")

    raw_action = payload["action"]
    if not isinstance(raw_action, str):
        raise ActionError(
            f"Field 'action' must be str, got {type(raw_action).__name__}"
        )

    try:
        kind = ActionType(raw_action)
    except ValueError as exc:
        raise ActionError(f"Unknown action: {raw_action}") from exc

    specs = _ACTION_SPECS[kind]
    specs_by_name = {spec.name: spec for spec in specs}
    raw_args = {key: value for key, value in payload.items() if key != "action"}

    extra_keys = [key for key in raw_args if key not in specs_by_name]
    if extra_keys:
        raise ActionError(
            f"Unexpected argument(s) for '{kind}': {', '.join(map(str, extra_keys))}"
        )

    validated: dict[str, str] = {}
    for spec in specs:
        if spec.name not in raw_args:
            if spec.required:
                raise ActionError(
                    f"Missing required argument '{spec.name}' for '{kind}'"
                )
            continue
        validated[spec.name] = _validate_arg(spec, raw_args[spec.name])

    return Action(kind=kind, args=MappingProxyType(validated))


def safe_parse(data: Any) -> Action:
    """Parse an action without raising; errors become Action(none) with reason."""
    try:
        return parse_action(data)
    except ActionError as exc:
        sanitized = "".join(" " if _has_control_chars(ch) else ch for ch in str(exc))
        msg = " ".join(sanitized.split())
        reason = f"invalid: {msg}"[:_NONE_REASON_MAX_LEN]
        return Action(
            kind=ActionType.NONE,
            args=MappingProxyType({"reason": reason}),
        )
