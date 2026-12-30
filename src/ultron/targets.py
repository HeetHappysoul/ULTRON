"""Find the thing on the screen someone means, such as "the Sign in button".

pick_targets is plain logic. TargetFinder asks Windows (UI Automation, the interface that
screen readers use) what can be clicked. Nothing is guessed from a picture.
"""

import re
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from difflib import SequenceMatcher
from typing import Any

import numpy as np
from numpy.typing import NDArray

from ultron.router import normalize
from ultron.sounds import SOUND_SCORE, sounds_like

_NEAR_SCORE = 0.8
_CLEAR_LEAD = 0.05
_ALL_INSIDE = 4  # TreeScope_Descendants
_LONG_NAME = 4  # Words. Longer names are usually titles, not buttons.
MAX_NUMBERS = 99
_POINTS = ((50, 50), (12, 25), (88, 75), (25, 50), (75, 50))  # Percent across and down.
_MAX_DEPTH = 12

Rect = tuple[int, int, int, int]  # Left, top, right, bottom, in real pixels.

# What people call things -> the kinds Windows may use for them.
ROLE_WORDS: dict[str, frozenset[str]] = {
    "button": frozenset(["button", "tab", "menu", "link"]),
    "icon": frozenset(["button", "link", "item", "image"]),
    "link": frozenset(["link"]),
    "tab": frozenset(["tab"]),
    "menu": frozenset(["menu", "button"]),
    "option": frozenset(["menu", "item", "radio", "check", "button"]),
    "item": frozenset(["item", "menu"]),
    "checkbox": frozenset(["check", "button"]),
    "check box": frozenset(["check", "button"]),
    "switch": frozenset(["check", "button"]),
    "box": frozenset(["box", "check"]),
    "field": frozenset(["box"]),
    "file": frozenset(["item"]),
    "folder": frozenset(["item"]),
}

# How a click is judged: words that delete or pay are refused. Names known to be harmless
# and links to another page are clicked at once. Everything else asks first.
_REFUSED = frozenset(
    [
        "delete", "erase", "uninstall", "wipe", "trash", "permanently", "destroy",
        "terminate", "deactivate", "buy", "pay", "purchase", "checkout", "donate",
        "withdraw", "sell", "invest", "bid",
    ]
)
_REFUSED_PHRASES = (
    "empty recycle bin", "recycle bin", "move to bin", "factory reset", "reset this pc",
    "drop table", "drop database", "force push", "close account", "place order",
    "place your order", "order now", "complete order", "confirm order", "submit order",
    "to payment", "make payment", "confirm payment", "submit payment", "complete payment",
    "check out", "transfer money", "send money",
)
# These ask even in a name that is a link to another page.
_ASK_FIRST = frozenset(
    [
        "remove", "send", "submit", "post", "publish", "share", "reply", "discard", "reset",
        "restart", "install", "subscribe", "unsubscribe", "agree", "accept", "allow",
        "confirm", "clear", "block", "leave", "run", "approve", "decline", "end",
        "transfer", "merge", "replace", "overwrite", "tweet", "logout", "signout",
        "shutdown", "format", "close", "quit", "exit", "revoke", "book",
    ]
)
_ASK_PHRASES = ("sign out", "log out", "shut down", "dont save", "turn off")
# Clicked at once if the name has no other words than these, such as "Show more videos".
# Left out on purpose: "open" (could start a downloaded program) and "print".
_SAFE_WORDS = frozenset(
    [
        # Moving around
        "search", "find", "go", "back", "forward", "next", "previous", "prev", "page", "pages",
        "home", "menu", "tab", "tabs", "main", "sidebar", "navigation", "top", "bottom", "up",
        "down", "left", "right", "first", "last", "show", "hide", "view", "see", "more", "less",
        "all", "expand", "collapse", "read", "details", "help", "about", "info", "information",
        "settings", "options", "tools", "filter", "filters", "sort", "refresh", "reload",
        "zoom", "full", "screen", "fullscreen", "minimize", "maximize",
        # Playing
        "play", "pause", "mute", "unmute", "volume", "captions", "subtitles", "shuffle",
        "replay", "rewind", "theater", "mode", "skip", "ad", "ads", "video", "videos", "song",
        "songs", "music", "audio", "player", "speed", "quality",
        # Places
        "downloads", "documents", "pictures", "desktop", "history", "bookmarks", "favorites",
        "library", "images", "maps", "news", "trending", "notifications", "inbox", "calendar",
        "guide",
        # Writing, where Ctrl+Z helps
        "new", "copy", "cut", "undo", "redo", "bold", "italic", "underline", "save", "as",
        "compose", "edit", "file",
        # Calculator
        "zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "plus",
        "minus", "multiply", "divide", "equals", "decimal", "separator", "percent",
        # Small words, and the key names YouTube adds to its buttons
        "a", "an", "the", "to", "of", "in", "out", "for", "from", "and", "by", "with", "this",
        "window", "results", "result", "voice", "image", "keyboard", "shortcut", "google",
        "sponsored", "content", "contents",
    ]
)
_SAFE_NAMES = frozenset(["cancel", "not now", "no thanks", "maybe later", "dismiss", "got it"])
_KEY_NAME_RE = re.compile(
    r" keyboard shortcut .*$| ?\((?:ctrl|alt|shift|f\d+)\b[^)]*\)$", re.IGNORECASE
)
# In a link's address, these words mean that opening it already does something.
_ACTING_LINKS = _REFUSED | frozenset(
    ["payment", "remove", "revoke", "confirm", "cancel", "unsubscribe", "logout", "signout"]
)
_AGREEING = frozenset(["yes", "ok", "okay", "continue", "proceed", "yes to all", "im sure"])
_DIALOG_TEXTS = 40  # More text than this is a page, not a question.
_PROGRAM_RE = re.compile(r"\.(exe|msi|bat|cmd|ps1|vbs|js|reg|scr|com|lnk)$", re.IGNORECASE)

_ONES = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"]
_TENS = ["twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]
_HEARD_AS = {"won": 1, "to": 2, "too": 2, "for": 4, "ate": 8, "tree": 3}
_NUMBER_RE = re.compile(
    r"^(?:(?:click|press|select|choose|pick|open|tap)(?: on)? )?(?:the )?(?:number )?(.+)$"
)


@dataclass(frozen=True)
class Target:
    """One thing in the window in front that can be clicked."""

    name: str
    role: str
    rect: Rect
    element: Any = field(default=None, compare=False, repr=False)
    in_menu: bool = field(default=False, compare=False)  # In a menu that is open now.
    address: str = field(default="", compare=False)  # Where a link leads.
    opens: bool = field(default=False, compare=False)  # Only opens a menu or a list.


def read_number(said: str) -> int | None:
    """Read "2", "two", "twenty one" or a misheard "to". None for anything else."""
    words = normalize(said).split()
    if len(words) == 1 and words[0].isascii() and words[0].isdigit():
        return int(words[0])
    if len(words) == 1 and words[0] in _HEARD_AS:
        return _HEARD_AS[words[0]]
    if len(words) == 1 and words[0] in _ONES:
        return _ONES.index(words[0])
    if words and words[0] in _TENS and len(words) <= 2:
        ones = _ONES.index(words[1]) if len(words) == 2 and words[1] in _ONES[1:10] else 0
        if len(words) == 1 or ones:
            return 20 + 10 * _TENS.index(words[0]) + ones
    return None


def chosen_number(said: str) -> int | None:
    """The number in an answer such as "click number two". None if there is more to it."""
    match = _NUMBER_RE.match(normalize(said))
    if match is None:
        return None
    number = read_number(match[1])
    return number if number is not None else read_number(match[1].removesuffix(" one"))


def split_role(said: str) -> tuple[str, str]:
    """Take the kind off a name: "sign in button" -> ("sign in", "button")."""
    for word in sorted(ROLE_WORDS, key=len, reverse=True):
        for ending in (word, f"{word}s"):
            if said == ending:
                return "", word
            if said.endswith(f" {ending}"):
                return said[: -len(ending) - 1].strip(), word
    return said, ""


def _is_refused(name: str) -> bool:
    return bool(_REFUSED & set(name.split())) or any(
        f" {phrase} " in f" {name} " for phrase in _REFUSED_PHRASES
    )


def is_agreeing(target: Target) -> bool:
    """A "Yes" or "OK". What it agrees to is written somewhere else.

    The kind does not matter: many websites build these from links or plain areas.
    """
    return normalize(target.name) in _AGREEING


def danger_of_yes(around: Sequence[str]) -> str:
    """Judge a "Yes" button by the words next to it, such as "Delete this file?"."""
    small = len(around) <= _DIALOG_TEXTS
    return "refuse" if small and any(_is_refused(normalize(text)) for text in around) else "ask"


def _is_safe(name: str) -> bool:
    """A name that is known, and says nothing else: "Next page", but not "Next: pay"."""
    words = normalize(_KEY_NAME_RE.sub("", name)).split()
    return " ".join(words) in _SAFE_NAMES or (
        bool(words) and all(word in _SAFE_WORDS or word.isdigit() for word in words)
    )


def _only_opens_a_page(address: str) -> bool:
    """A normal web link. Not one that acts, runs a script, or downloads a program."""
    if not address.lower().startswith(("http://", "https://")) or address.endswith("#"):
        return False
    path = address.partition("://")[2].partition("/")[2]
    for part in re.split(r"[/?&=#]", path):
        words = [word for word in re.split(r"[^a-z]+", part.lower()) if word]
        # "/how-to-delete-a-file" is a title. "/delete" is an action.
        if len(words) < _LONG_NAME and _ACTING_LINKS & set(words):
            return False
    return not _PROGRAM_RE.search(path.partition("?")[0])


def danger(target: Target, how: str = "") -> str:
    """"refuse" for deleting and paying, '' if it is known to be harmless, else "ask"."""
    name = normalize(target.name)
    words = name.split()
    if how == "double" and _PROGRAM_RE.search(target.name.strip()):
        return "ask"
    if not words:
        return "ask"  # An icon without a name could do anything.
    is_title = target.role in ("link", "item", "text") and len(words) > _LONG_NAME
    if _is_refused(name) and how != "right":
        # "How to delete a file" is most likely the title of a page, not a button.
        return "ask" if is_title or target.role == "tab" else "refuse"
    if how == "right" or target.role == "tab":
        return ""  # Only opens a menu, or shows another page.
    if not is_title and (
        _ASK_FIRST & set(words) or any(f" {phrase} " in f" {name} " for phrase in _ASK_PHRASES)
    ):
        return "ask"
    if target.role == "link" and target.address:
        return "" if _only_opens_a_page(target.address) else "ask"
    # Choosing a file, ticking a box or putting the cursor somewhere can be undone.
    harmless = target.opens or target.role in ("item", "check", "radio", "box")
    return "" if harmless or _is_safe(target.name) else "ask"


_SLACK = 4  # Pixels. Edges rarely line up exactly.


def _size(rect: Rect) -> int:
    return (rect[2] - rect[0]) * (rect[3] - rect[1])


def _nested(rects: NDArray[np.int32], rect: Rect) -> NDArray[np.intp]:
    """Which of these lie inside the given one, or around it."""
    left, top, right, bottom = rect
    inside = (
        (rects[:, 0] >= left - _SLACK) & (rects[:, 1] >= top - _SLACK)
        & (rects[:, 2] <= right + _SLACK) & (rects[:, 3] <= bottom + _SLACK)
    )
    around = (
        (rects[:, 0] <= left + _SLACK) & (rects[:, 1] <= top + _SLACK)
        & (rects[:, 2] >= right - _SLACK) & (rects[:, 3] >= bottom - _SLACK)
    )
    return np.flatnonzero(inside | around)


def merge_same(targets: Sequence[Target]) -> list[Target]:
    """Windows often lists one thing twice: a row, and the link inside it. Keep one.

    Comparing every pair by itself took 5 seconds on a page with 1,500 links.
    """
    kept: list[Target] = []
    names: list[str] = []
    rects = np.empty((len(targets), 4), dtype=np.int32)
    # Named things first, then small before large.
    for target in sorted(targets, key=lambda item: (not item.name, _size(item.rect))):
        name = normalize(target.name)
        twin = False
        for index in _nested(rects[: len(kept)], target.rect):
            known = names[index]
            if not name or (known and (name.startswith(known) or known.startswith(name))):
                twin = True
                break
        if not twin:
            rects[len(kept)] = target.rect
            kept.append(target)
            names.append(name)
    return in_reading_order(kept)


def in_reading_order(targets: Sequence[Target]) -> list[Target]:
    """Top to bottom, then left to right. Things on almost the same line count as one."""
    return sorted(targets, key=lambda item: (item.rect[1] // 24, item.rect[0]))


def pick_targets(targets: Sequence[Target], said: str) -> tuple[list[Target], bool]:
    """Return what fits, and whether the name was really there.

    False means it was only spelled or sounded alike, so Ultron must ask.
    """
    found, sure = _pick(targets, normalize(said))
    if not (found and sure) and said.lower().startswith("my "):
        # "My folder" may be its real name, or just the way people talk.
        shorter = _pick(targets, normalize(said[3:]))
        found, sure = shorter if shorter[0] else (found, sure)
    # A click behind an open menu would only close the menu.
    return [target for target in found if target.in_menu] or found, sure


def _pick(targets: Sequence[Target], whole: str) -> tuple[list[Target], bool]:
    name, role = split_role(whole)
    kinds = ROLE_WORDS.get(role, frozenset())
    if not name:
        called = [t for t in targets if normalize(t.name) == whole]  # A menu named "File".
        return merge_same(called or [t for t in targets if t.role in kinds]), True

    spoken = [name]
    number = read_number(name)
    if number is not None and number < len(_ONES):
        spoken += [str(number), _ONES[number]]  # Calculator calls its 5 key "Five".
    squeezed = {text.replace(" ", "") for text in spoken}
    words = name.split()
    names = [normalize(target.name) for target in targets]

    def _holds(text: str) -> bool:
        parts = text.split()
        return set(words) <= set(parts)

    levels = (
        lambda text: text == whole,
        lambda text: text.replace(" ", "") in squeezed,
        lambda text: text.startswith(f"{name} "),
        lambda text: f" {name} " in f" {text} ",
        _holds,
    )
    for fits in levels:
        found = [t for t, text in zip(targets, names, strict=True) if text and fits(text)]
        if found:
            return merge_same([t for t in found if t.role in kinds] or found), True
    return _alike(targets, names, name), False


def _alike(targets: Sequence[Target], names: Sequence[str], said: str) -> list[Target]:
    ranked = []
    for target, name in zip(targets, names, strict=True):
        if not name or abs(len(name.split()) - len(said.split())) > 1:
            continue
        spelled = SequenceMatcher(None, said, name, autojunk=False).ratio()
        sound = sounds_like(said, name) if len(name.split()) <= 3 else 0.0
        if spelled >= _NEAR_SCORE or sound >= SOUND_SCORE:
            ranked.append((max(spelled, sound), target))
    if not ranked:
        return []
    best = max(score for score, _target in ranked)
    return merge_same([target for score, target in ranked if score >= best - _CLEAR_LEAD])


class TargetFinder:
    """Everything that can be clicked in some windows, through Windows UI Automation."""

    def __init__(self) -> None:
        if sys.platform != "win32":
            raise RuntimeError("TargetFinder is only supported on Windows")
        import uiautomation as auto
        from uiautomation.uiautomation import _AutomationClient

        self._ui = _AutomationClient.instance().IUIAutomation
        ids, kinds = auto.PropertyId, auto.ControlType
        self._roles = {
            kinds.ButtonControl: "button",
            kinds.SplitButtonControl: "button",
            kinds.HyperlinkControl: "link",
            kinds.TabItemControl: "tab",
            kinds.MenuItemControl: "menu",
            kinds.ListItemControl: "item",
            kinds.TreeItemControl: "item",
            kinds.DataItemControl: "item",
            kinds.CheckBoxControl: "check",
            kinds.RadioButtonControl: "radio",
            kinds.EditControl: "box",
            kinds.ComboBoxControl: "box",
        }
        self._value_id = ids.ValueValueProperty
        self._expand_id = ids.IsExpandCollapsePatternAvailableProperty
        self._text_kind = kinds.TextControl
        self._image_kind = kinds.ImageControl
        self._request = self._ui.CreateCacheRequest()
        for prop in (ids.NameProperty, ids.ControlTypeProperty, ids.BoundingRectangleProperty):
            self._request.AddProperty(prop)

        def _is(prop: int, value: object) -> Any:
            return self._ui.CreatePropertyCondition(prop, value)

        seen = self._ui.CreateAndCondition(
            _is(ids.IsOffscreenProperty, False), _is(ids.IsEnabledProperty, True)
        )
        # Web pages also make plain areas clickable. Those say they can be "invoked".
        clickable = _is(ids.IsInvokePatternAvailableProperty, True)
        for kind in self._roles:
            clickable = self._ui.CreateOrCondition(clickable, _is(ids.ControlTypeProperty, kind))
        text = self._ui.CreateOrCondition(
            _is(ids.ControlTypeProperty, self._text_kind),
            _is(ids.ControlTypeProperty, self._image_kind),
        )
        self._clickable = self._ui.CreateAndCondition(seen, clickable)
        self._text = self._ui.CreateAndCondition(seen, text)

    def find(self, window: int, inside: Rect, *, words: bool = False) -> list[Target]:
        """List what can be clicked in a window. words: plain text and pictures instead."""
        try:
            root = self._ui.ElementFromHandle(window)
            wanted = self._text if words else self._clickable
            found = root.FindAllBuildCache(_ALL_INSIDE, wanted, self._request)
            targets = [self._read(found.GetElement(i), inside) for i in range(found.Length)]
        except Exception:  # noqa: BLE001 - the window closed or is redrawing: try again
            return []
        return [target for target in targets if target is not None]

    def _read(self, element: Any, inside: Rect) -> Target | None:
        rect = _clip(_rect(element.CachedBoundingRectangle), inside)
        if rect is None:
            return None
        kind = element.CachedControlType
        other = {self._text_kind: "text", self._image_kind: "image"}.get(kind, "area")
        name = " ".join(str(element.CachedName or "").split())
        return Target(name, self._roles.get(kind, other), rect, element)

    def in_use(self, inside: Rect) -> Target | None:
        """What Enter or the space bar would press right now."""
        try:
            return self._read(self._ui.GetFocusedElementBuildCache(self._request), inside)
        except Exception:  # noqa: BLE001 - nothing has the focus
            return None

    def more_about(self, target: Target) -> Target:
        """Add what decides whether a click is harmless. Asked only for the one chosen."""
        try:
            address = target.element.GetCurrentPropertyValue(self._value_id)
            opens = target.element.GetCurrentPropertyValue(self._expand_id)
        except Exception:  # noqa: BLE001 - it is gone: then nothing is known about it
            return target
        is_link = target.role == "link"
        return replace(target, address=str(address or "") if is_link else "", opens=bool(opens))

    def free_point(self, target: Target, rect: Rect) -> tuple[int, int] | None:
        """A point where a click reaches this thing. None if something covers it.

        The middle comes first. A link over two lines has nothing in its middle.
        """
        for across, down in _POINTS:
            x = rect[0] + (rect[2] - rect[0]) * across // 100
            y = rect[1] + (rect[3] - rect[1]) * down // 100
            hit = self._at(x, y)
            if hit is None:
                continue
            same_name = " ".join(str(hit.CachedName or "").split()) == target.name
            if same_name and target.name and _rect(hit.CachedBoundingRectangle) == rect:
                return x, y  # Most clicks end here, without asking about the parents.
            if self._holds(target.element, hit):
                return x, y
        return None

    def _at(self, x: int, y: int) -> Any:
        from ctypes.wintypes import POINT

        try:
            return self._ui.ElementFromPointBuildCache(POINT(x, y), self._request)
        except Exception:  # noqa: BLE001 - nothing there, or it is gone
            return None

    def _holds(self, outer: Any, inner: Any) -> bool:
        """True if they are the same thing, or one is somewhere inside the other."""
        walker = self._ui.RawViewWalker
        try:
            for _ in range(_MAX_DEPTH):
                if not inner:
                    return False
                if self._ui.CompareElements(outer, inner):
                    return True
                inner = walker.GetParentElement(inner)
        except Exception:  # noqa: BLE001 - it changed while looking
            return False
        return False

    @staticmethod
    def place_now(target: Target, inside: Rect) -> Rect | None:
        """Where it is at this moment. None if it is gone or has become something else."""
        try:
            name = " ".join(str(target.element.CurrentName or "").split())
            rect = _rect(target.element.CurrentBoundingRectangle)
        except Exception:  # noqa: BLE001 - the page replaced it
            return None
        return _clip(rect, inside) if name == target.name else None


def _rect(raw: Any) -> Rect:
    return int(raw.left), int(raw.top), int(raw.right), int(raw.bottom)


def _clip(rect: Rect, inside: Rect) -> Rect | None:
    left, top = max(rect[0], inside[0]), max(rect[1], inside[1])
    right, bottom = min(rect[2], inside[2]), min(rect[3], inside[3])
    return (left, top, right, bottom) if right - left >= 4 and bottom - top >= 4 else None
