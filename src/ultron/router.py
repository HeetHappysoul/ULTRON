import argparse
import json
import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from ultron.actions import Action, ActionError, ActionType, parse_action, safe_parse

_FILLERS: tuple[str, ...] = (
    "hey ultron",
    "a ultron",
    "okay ultron",
    "ok ultron",
    "could you",
    "would you",
    "can you",
    "ultron",
    "please",
    "um",
    "uh",
)

_NEGATION_PREFIXES: tuple[str, ...] = (
    "never mind",
    "do not",
    "dont",
    "never",
    "cancel",
    "stop",
)

_CONTRACTION_APOSTROPHE_RE = re.compile(r"(?<=\w)['\u2019](?=\w)")
_LEADING_FILLER_RE = re.compile(
    r"^(?:(?:hey|okay|ok|a)[\s,]+ultron|could\s+you|would\s+you|can\s+you|ultron|please|um|uh)(?:[\s,;:.!?-]+|$)",
    re.IGNORECASE,
)
_TYPE_CMD_RE = re.compile(r"^type\s+(.+)$", re.IGNORECASE | re.DOTALL)
_SEARCH_YOUTUBE_FOR_RE = re.compile(r"^search youtube for (.+)$")
_PLAY_ON_YOUTUBE_RE = re.compile(r"^play (.+) on youtube$")
_ORIG_SEARCH_YOUTUBE_FOR_RE = re.compile(
    r"^search\s+youtube\s+for\s+(.+)$", re.IGNORECASE
)
_ORIG_PLAY_ON_YOUTUBE_RE = re.compile(r"^play\s+(.+)\s+on\s+youtube$", re.IGNORECASE)

DEFAULT_RULES: dict[str, dict[str, str]] = {
    "open chrome": {"action": "open_app", "app": "chrome"},
    "launch chrome": {"action": "open_app", "app": "chrome"},
    "start chrome": {"action": "open_app", "app": "chrome"},
    "open google chrome": {"action": "open_app", "app": "chrome"},
    "launch google chrome": {"action": "open_app", "app": "chrome"},
    "start google chrome": {"action": "open_app", "app": "chrome"},
    "open notepad": {"action": "open_app", "app": "notepad"},
    "launch notepad": {"action": "open_app", "app": "notepad"},
    "start notepad": {"action": "open_app", "app": "notepad"},
    "open calculator": {"action": "open_app", "app": "calculator"},
    "launch calculator": {"action": "open_app", "app": "calculator"},
    "start calculator": {"action": "open_app", "app": "calculator"},
    "open file explorer": {"action": "open_app", "app": "explorer"},
    "launch file explorer": {"action": "open_app", "app": "explorer"},
    "start file explorer": {"action": "open_app", "app": "explorer"},
    "open explorer": {"action": "open_app", "app": "explorer"},
    "launch explorer": {"action": "open_app", "app": "explorer"},
    "start explorer": {"action": "open_app", "app": "explorer"},
    "open vs code": {"action": "open_app", "app": "vscode"},
    "launch vs code": {"action": "open_app", "app": "vscode"},
    "start vs code": {"action": "open_app", "app": "vscode"},
    "open vscode": {"action": "open_app", "app": "vscode"},
    "launch vscode": {"action": "open_app", "app": "vscode"},
    "start vscode": {"action": "open_app", "app": "vscode"},
    "open brave": {"action": "open_app", "app": "brave"},
    "launch brave": {"action": "open_app", "app": "brave"},
    "start brave": {"action": "open_app", "app": "brave"},
    "new tab": {"action": "new_tab"},
    "open new tab": {"action": "new_tab"},
    "open a new tab": {"action": "new_tab"},
    "close tab": {"action": "close_tab"},
    "close this tab": {"action": "close_tab"},
    "close the tab": {"action": "close_tab"},
    "close current tab": {"action": "close_tab"},
}


@dataclass(frozen=True)
class RouteResult:
    """Outcome of routing an input utterance against deterministic rules."""

    action: Action | None
    matched_rule: str | None


def _strip_edge_fillers(text: str) -> str:
    current = text
    while current:
        changed = False
        for filler in _FILLERS:
            if current == filler:
                return ""
            if current.startswith(filler + " "):
                current = current[len(filler) + 1 :]
                changed = True
                break
        if changed:
            continue
        for filler in _FILLERS:
            if current.endswith(" " + filler):
                current = current[: -len(filler) - 1]
                changed = True
                break
        if not changed:
            break
    return current


def normalize(text: str) -> str:
    """Normalize text for exact rule matching and strip edge filler words."""
    normalized = unicodedata.normalize("NFKC", text).lower()
    normalized = _CONTRACTION_APOSTROPHE_RE.sub("", normalized)
    normalized = "".join(
        " " if unicodedata.category(ch).startswith("P") else ch for ch in normalized
    )
    normalized = " ".join(normalized.split())
    return _strip_edge_fillers(normalized)


def strip_leading_fillers(original: str) -> str:
    """Drop "hey Ultron", "please" and similar openings, keeping the original case."""
    rest = original.lstrip()
    while rest:
        match = _LEADING_FILLER_RE.match(rest)
        if not match:
            break
        rest = rest[match.end() :].lstrip()
    return rest


def _strip_one_trailing_dot(text: str) -> str:
    cleaned = text.strip()
    if cleaned.endswith("."):
        cleaned = cleaned[:-1].strip()
    return cleaned


def _extract_type_text(original: str) -> str | None:
    rest = strip_leading_fillers(original)
    cmd_match = _TYPE_CMD_RE.match(rest)
    if not cmd_match:
        return None
    return _strip_one_trailing_dot(cmd_match.group(1)) or None


def _extract_youtube_query(
    original: str,
    pattern: re.Pattern[str],
    fallback: str,
) -> str:
    rest = _strip_one_trailing_dot(strip_leading_fillers(original))
    match = pattern.match(rest)
    if match:
        extracted = match.group(1).strip()
        if extracted:
            return extracted
    return fallback


class RuleRouter:
    """Deterministic exact-match and anchored-template command router."""

    def __init__(
        self,
        rules: Mapping[str, Mapping[str, str]] = DEFAULT_RULES,
    ) -> None:
        validated: dict[str, Action] = {}
        for phrase, payload in rules.items():
            norm_phrase = normalize(phrase)
            if not norm_phrase:
                raise ActionError("Rule phrase cannot be empty")
            validated[norm_phrase] = parse_action(dict(payload))
        self._rules = validated

    def route(self, text: str) -> RouteResult:
        """Route a user utterance to an Action, or action=None if unmatched."""
        if not text or not text.strip():
            return RouteResult(
                action=Action(kind=ActionType.NONE, args={"reason": "empty"}),
                matched_rule="empty",
            )

        norm = normalize(text)
        if not norm:
            return RouteResult(
                action=Action(kind=ActionType.NONE, args={"reason": "empty"}),
                matched_rule="empty",
            )

        if any(
            norm == prefix or norm.startswith(prefix + " ")
            for prefix in _NEGATION_PREFIXES
        ):
            return RouteResult(
                action=Action(kind=ActionType.NONE, args={"reason": "negation"}),
                matched_rule="negation",
            )

        exact_action = self._rules.get(norm)
        if exact_action is not None:
            return RouteResult(action=exact_action, matched_rule=norm)

        yt_for_match = _SEARCH_YOUTUBE_FOR_RE.match(norm)
        if yt_for_match:
            query = _extract_youtube_query(
                text, _ORIG_SEARCH_YOUTUBE_FOR_RE, yt_for_match.group(1)
            )
            action = safe_parse({"action": "search_youtube", "query": query})
            return RouteResult(
                action=action,
                matched_rule="search youtube for <query>",
            )

        play_yt_match = _PLAY_ON_YOUTUBE_RE.match(norm)
        if play_yt_match:
            query = _extract_youtube_query(
                text, _ORIG_PLAY_ON_YOUTUBE_RE, play_yt_match.group(1)
            )
            action = safe_parse({"action": "search_youtube", "query": query})
            return RouteResult(
                action=action,
                matched_rule="play <query> on youtube",
            )

        typed_text = _extract_type_text(text)
        if typed_text is not None:
            action = safe_parse({"action": "type_text", "text": typed_text})
            return RouteResult(action=action, matched_rule="type <text>")

        return RouteResult(action=None, matched_rule=None)


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint for inspecting normalized text and routed Action JSON."""
    try:
        parser = argparse.ArgumentParser(
            description="Route a text command with Ultron rules."
        )
        parser.add_argument("text", help="Input command text to route.")
        args = parser.parse_args(argv)

        router = RuleRouter()
        normalized = normalize(args.text)
        result = router.route(args.text)
        output = {
            "normalized": normalized,
            "matched_rule": result.matched_rule,
            "action": result.action.to_dict() if result.action is not None else None,
        }
        print(json.dumps(output, indent=2))
        return 0
    except KeyboardInterrupt:
        print("Stopped.", flush=True)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
