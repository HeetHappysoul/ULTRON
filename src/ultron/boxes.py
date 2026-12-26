"""Find the text box someone means, such as "the search box".

pick_boxes is plain logic. BoxFinder asks Windows (UI Automation, the interface that
screen readers use) which text boxes the window in front has.
"""

import re
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Any

from ultron.router import normalize

_NEAR_SCORE = 0.8
_ALL_INSIDE = 4  # TreeScope_Descendants
_PLAIN_WORDS = frozenset(["text", "input", "typing", "box", "field", "tab", "bar", "area"])
_ADDRESS_NAMES = frozenset(["address", "url", "web address", "link", "website"])


@dataclass(frozen=True)
class TextBox:
    """One place to type in the window in front."""

    key: int
    name: str
    hint: str = ""
    focused: bool = False
    is_password: bool = False
    is_address: bool = False


def box_words(said: str) -> str:
    """Keep only the words that tell boxes apart: "search text box" -> "search"."""
    return " ".join(w for w in normalize(said).split() if w not in _PLAIN_WORDS)


def is_search_box(box: TextBox) -> bool:
    """True for boxes where new text should replace the old: search, find and filter."""
    return bool({"search", "find", "filter"} & set(normalize(box.name).split()))


def _one_or_focused(boxes: list[TextBox]) -> list[TextBox]:
    focused = [box for box in boxes if box.focused]
    return focused if len(focused) == 1 else boxes


def pick_boxes(boxes: Sequence[TextBox], said: str) -> list[TextBox]:
    """Return the box that fits, several if it is unclear, or none.

    A browser's address bar is called "Address and search bar", so it is tried last.
    Otherwise "the search box" could mean the address bar on every website.
    """
    wanted = box_words(said)
    page = [box for box in boxes if not box.is_address]
    address = [box for box in boxes if box.is_address]
    if wanted in _ADDRESS_NAMES and address:
        return _one_or_focused(address)
    if not wanted:
        focused = [box for box in boxes if box.focused]
        return focused if len(focused) == 1 else page

    words = set(wanted.split())
    squeezed = wanted.replace(" ", "")

    def _same(box: TextBox) -> bool:
        return box_words(box.name).replace(" ", "") == squeezed

    def _in_name(box: TextBox) -> bool:
        return words <= set(normalize(box.name).split())

    def _in_hint(box: TextBox) -> bool:
        return words <= set(normalize(box.hint).split())

    def _near(box: TextBox) -> bool:
        name = box_words(box.name)
        return SequenceMatcher(None, wanted, name, autojunk=False).ratio() >= _NEAR_SCORE

    for group in (page, address):
        for fits in (_same, _in_name, _in_hint, _near):
            found = [box for box in group if fits(box)]
            if found:
                return _one_or_focused(found)
    return []


def contains_text(value: str, text: str) -> bool:
    """Check that typed text arrived exactly, ignoring only how spaces were stored."""

    def _plain(raw: str) -> str:
        return re.sub(r"\s+", " ", raw.replace("\u200b", "")).strip()

    return _plain(text) in _plain(value)


class BoxFinder:
    """Text boxes of one window, through Windows UI Automation."""

    def __init__(self) -> None:
        if sys.platform != "win32":
            raise RuntimeError("BoxFinder is only supported on Windows")
        import uiautomation as auto
        from uiautomation.uiautomation import _AutomationClient

        # The package walks the screen one item at a time, about 1.7 s on a web page.
        # Asking Windows for all text boxes in a single call takes about 0.1 s.
        self._ui = _AutomationClient.instance().IUIAutomation
        self._ids = auto.PropertyId
        self._types = auto.ControlType
        self._elements: list[Any] = []
        self._condition = self._text_box_condition()
        self._request = self._ui.CreateCacheRequest()
        ids = self._ids
        for prop in (
            ids.ControlTypeProperty,
            ids.NameProperty,
            ids.HelpTextProperty,
            ids.ClassNameProperty,
            ids.HasKeyboardFocusProperty,
            ids.IsPasswordProperty,
            ids.IsValuePatternAvailableProperty,
            ids.ValueIsReadOnlyProperty,
            ids.IsTextPatternAvailableProperty,
        ):
            self._request.AddProperty(prop)

    def _text_box_condition(self) -> Any:
        ids, types, ui = self._ids, self._types, self._ui
        kinds = [
            ui.CreatePropertyCondition(ids.ControlTypeProperty, kind)
            for kind in (types.EditControl, types.ComboBoxControl, types.DocumentControl)
        ]
        condition = ui.CreateOrCondition(ui.CreateOrCondition(kinds[0], kinds[1]), kinds[2])
        for prop, value in (
            (ids.IsKeyboardFocusableProperty, True),
            (ids.IsEnabledProperty, True),
            (ids.IsOffscreenProperty, False),
        ):
            condition = ui.CreateAndCondition(
                condition, ui.CreatePropertyCondition(prop, value)
            )
        return condition

    def find(self, window: int) -> list[TextBox]:
        """List the text boxes in a window that can be typed into."""
        try:
            root = self._ui.ElementFromHandle(window)
            found = root.FindAllBuildCache(_ALL_INSIDE, self._condition, self._request)
            self._elements = [found.GetElement(i) for i in range(found.Length)]
            boxes = [self._read(key, el) for key, el in enumerate(self._elements)]
        except Exception:  # noqa: BLE001 - the window closed or is redrawing: try again
            return []
        return [box for box in boxes if box is not None]

    def _read(self, key: int, element: Any) -> TextBox | None:
        ids = self._ids
        get = element.GetCachedPropertyValue
        kind = get(ids.ControlTypeProperty)
        has_value = get(ids.IsValuePatternAvailableProperty)
        if has_value and get(ids.ValueIsReadOnlyProperty):
            return None  # A web page or a label, not a place to type.
        if kind == self._types.DocumentControl and not has_value:
            return None
        if kind == self._types.ComboBoxControl and not get(ids.IsTextPatternAvailableProperty):
            return None  # A drop-down list. Typing would change the choice.
        name = str(get(ids.NameProperty) or "")
        program_class = str(get(ids.ClassNameProperty) or "").lower()
        return TextBox(
            key=key,
            name=name,
            hint=str(get(ids.HelpTextProperty) or ""),
            focused=bool(get(ids.HasKeyboardFocusProperty)),
            is_password=bool(get(ids.IsPasswordProperty)),
            is_address="omnibox" in program_class or name.lower().startswith("address"),
        )

    def focus(self, key: int) -> None:
        """Put the cursor in a box."""
        self._elements[key].SetFocus()

    def has_focus(self, key: int) -> bool:
        """True when typing would go into this box, and it does not hide its text."""
        element = self._elements[key]
        try:
            return bool(element.CurrentHasKeyboardFocus) and not element.CurrentIsPassword
        except Exception:  # noqa: BLE001 - the page replaced this box
            return False

    def shows(self, key: int, text: str) -> bool | None:
        """Check that a box contains the text. None if its text cannot be read.

        Some pages move the cursor to a second box when the first is used, so the box
        that has the cursor now counts too.
        """
        readable = False
        for get_element in (lambda: self._elements[key], self._ui.GetFocusedElement):
            value = self._value(get_element)
            if value is None:
                continue
            readable = True
            if contains_text(value, text):
                return True
        return False if readable else None

    def focus_shows(self, text: str) -> bool | None:
        """Check the box with the cursor. None if its text cannot be read."""
        value = self._value(self._ui.GetFocusedElement)
        return None if value is None else contains_text(value, text)

    def text(self, key: int) -> str:
        """Text in a box, or '' if it cannot be read."""
        return self._value(lambda: self._elements[key]) or ""

    def _value(self, get_element: Callable[[], Any]) -> str | None:
        """Text in a box, or None if it is hidden, unreadable or gone."""
        has_value = self._ids.IsValuePatternAvailableProperty
        try:
            element = get_element()
            if element.CurrentIsPassword or not element.GetCurrentPropertyValue(has_value):
                return None
            return str(element.GetCurrentPropertyValue(self._ids.ValueValueProperty) or "")
        except Exception:  # noqa: BLE001 - the page replaced this box
            return None
