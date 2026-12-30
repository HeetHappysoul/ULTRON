import argparse
import json
import math
import re
import sys
import threading
import time
import urllib.parse
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Protocol

from ultron.actions import ASSISTANT_KINDS, Action, ActionType
from ultron.apps import AppCatalog, InstalledApp, WindowInfo, spoken
from ultron.bar import NUMBERS_S, Mark
from ultron.boxes import TextBox, is_search_box, pick_boxes
from ultron.config import Config, load_config
from ultron.router import RuleRouter, normalize
from ultron.targets import (
    MAX_NUMBERS,
    Target,
    chosen_number,
    danger,
    danger_of_yes,
    is_agreeing,
    merge_same,
    pick_targets,
)
from ultron.win_backend import WindowsBackend

_TYPE_CHUNK_SIZE = 16


class ExecError(Exception):
    """Raised when an action cannot be turned into a valid execution plan."""


@dataclass(frozen=True)
class Launch:
    """Launch an allowlisted target."""

    target: str


@dataclass(frozen=True)
class WaitForeground:
    """Poll foreground window title until it contains the expected substring."""

    title_contains: str


@dataclass(frozen=True)
class RequireBrowser:
    """Verify a known browser process is currently in focus."""

    files: bool = False  # File Explorer will do too.


@dataclass(frozen=True)
class RequireAnyWindow:
    """Verify some non-empty window title is currently in focus."""


@dataclass(frozen=True)
class RequireOpenWindow:
    """Verify a window is in front, not the desktop. Terminals are fine."""


@dataclass(frozen=True)
class RequireClosableWindow:
    """Verify the window in focus is a normal app: not the desktop, not a terminal."""


@dataclass(frozen=True)
class Hotkey:
    """Press a chord of keys."""

    keys: tuple[str, ...]
    sure: bool = False  # The user said yes to exactly this.


@dataclass(frozen=True)
class TypeText:
    """Type plain text into the focused window."""

    text: str


@dataclass(frozen=True)
class OpenUrl:
    """Open a URL in the default browser."""

    url: str


@dataclass(frozen=True)
class WindowCommand:
    """Minimize, maximize, snap or politely close the window in focus."""

    command: str


@dataclass(frozen=True)
class LaunchInstalled:
    """Launch an app from the Start menu list by its Windows ID."""

    app: InstalledApp


@dataclass(frozen=True)
class WaitForApp:
    """Poll until a window of this app is in front."""

    app: InstalledApp


@dataclass(frozen=True)
class SwitchToApp:
    """Bring an open app forward, or open it if it is not running."""

    app: InstalledApp


@dataclass(frozen=True)
class FrontOrOpen:
    """Use this app if it is in front. If not, open it, so old notes are left alone."""

    app: InstalledApp


@dataclass(frozen=True)
class CloseApp:
    """Ask every window of this app to close, then check that they did."""

    app: InstalledApp


@dataclass(frozen=True)
class TypeInBox:
    """Find a text box in the window in front, type into it and check the result."""

    box: str
    text: str


@dataclass(frozen=True)
class SearchHere:
    """Search the site in the browser tab in front, or use the given address."""

    query: str
    site: str  # Only this site counts. Empty means any known site.
    otherwise: str


@dataclass(frozen=True)
class ClickOn:
    """Find something by name in the window in front and click it."""

    name: str
    how: str = ""  # double or right. Empty means one normal click.
    nth: int = 0
    sure: bool = False


@dataclass(frozen=True)
class ShowNumbers:
    """Put a number on everything that can be clicked, or take the numbers away."""

    on: bool


@dataclass(frozen=True)
class LockPC:
    """Show the Windows lock screen."""


Step = (
    Launch
    | WaitForeground
    | RequireBrowser
    | RequireAnyWindow
    | RequireOpenWindow
    | Hotkey
    | TypeText
    | OpenUrl
    | RequireClosableWindow
    | WindowCommand
    | LockPC
    | ClickOn
    | ShowNumbers
    | LaunchInstalled
    | WaitForApp
    | CloseApp
    | SwitchToApp
    | FrontOrOpen
    | TypeInBox
    | SearchHere
)

_VOLUME_TAPS = 5  # Windows moves the volume 2% per tap, so this is 10%.
_VOLUME_KEYS = {"up": "media_volume_up", "down": "media_volume_down"}
_MEDIA_KEYS = {
    "play_pause": "media_play_pause",
    "stop": "media_stop",
    "next": "media_next",
    "previous": "media_previous",
}
_EDIT_KEYS: dict[str, tuple[str, ...]] = {
    "copy": ("ctrl", "c"),
    "paste": ("ctrl", "v"),
    "undo": ("ctrl", "z"),
    "redo": ("ctrl", "y"),
    "select_all": ("ctrl", "a"),
    "save": ("ctrl", "s"),
    "enter": ("enter",),
}
# Kinds of windows that belong to terminals, whatever program runs in them.
_TERMINAL_CLASSES = frozenset(
    ["consolewindowclass", "cascadia_hosting_window_class", "mintty", "putty", "kitty",
     "virtualconsoleclass"]
)
_DIALOG_CLASS = "#32770"  # From File Explorer, this is the Windows Run box.
_FOCUS_WAIT_S = 1.0
_CONFIRM_WAIT_S = 2.0
_PAGE_SETTLE_S = 1.0
_MAX_BOX_NAME = 40
_CALM_WAIT_S = 0.4  # Nothing is loading, so what is not here now will not come.
_LOADING_S = 3.0  # After Ultron did something, a menu or page may still be opening.
_WAKE_S = 2.0  # Browsers describe a page to other programs only after being asked.
_ASLEEP_AFTER_S = 30.0
_ALIKE_WAIT_S = 0.6  # Give the right name this long before settling for a similar one.
_FRESH_S = 10.0  # How long a look taken while the user was talking stays useful.
_JUST_SEEN_S = 3.0  # Recent enough to count as the first look.
_CLOSE_WAIT_S = 2.0
_LOOK_AGAIN_S = 0.2  # Between two looks for a save question while an app closes.
_NAME_QUESTION_S = 0.8  # How long to try to read a question that blocks a window.
_CURSOR_WAIT_S = 1.0  # A new window is there before its text area can take letters.
_SETTLE_S = 0.3  # Then it still loses letters for a moment, while it draws itself.
_NEW_WINDOW_S = 0.8  # If the app was already in front, its new window comes later.

# The buttons of "Do you want to save your changes?", in the words Ultron accepts.
SAVE_BUTTONS = {
    "save": frozenset(["save", "save all", "save changes"]),
    "discard": frozenset(
        ["dont save", "do not save", "dont save changes", "discard", "discard changes",
         "close without saving"]
    ),
    "cancel": frozenset(["cancel", "keep editing"]),
}
_ZOOM_KEYS = {"in": ("ctrl", "="), "out": ("ctrl", "-"), "reset": ("ctrl", "0")}
_NAVIGATE_KEYS = {
    "back": ("alt", "left"),
    "forward": ("alt", "right"),
    "refresh": ("f5",),
    "next_tab": ("ctrl", "tab"),
    "previous_tab": ("ctrl", "shift", "tab"),
    "reopen_tab": ("ctrl", "shift", "t"),
}
_SCROLL_KEYS = {
    "up": ("page_up",), "down": ("page_down",), "top": ("ctrl", "home"), "bottom": ("ctrl", "end"),
}
_DESKTOP_TITLE = "program manager"
_NO_APPS = AppCatalog()
_BEHIND_WAIT_S = 2.0  # An app that is open but hidden gets this long to come forward.
_NUDGE_AFTER_S = 0.5
# Where each site keeps its search page. Only sites whose address is known for sure.
_SITE_SEARCH = {
    "youtube.com": "www.youtube.com/results?search_query=",
    "github.com": "github.com/search?q=",
    "google.com": "www.google.com/search?q=",
}


def _file_name(title: str) -> str:
    """"*notes.txt - Notepad" becomes "notes.txt"."""
    name = re.split(r" [-\u2013\u2014] ", title.strip(" *\u25cf"))[0].strip()
    return name if len(name) <= _MAX_BOX_NAME else f"{name[:_MAX_BOX_NAME].rstrip()}..."


def resolve_app(name: str, config: Config, catalog: AppCatalog) -> InstalledApp | None:
    """Find the installed app behind a [apps] name or a Start menu name."""
    entry = config.apps.get(name)
    if entry is None:
        return catalog.get(name)
    for said in (spoken(entry.window_title), spoken(name)):
        found = catalog.matches(said)
        if len(found) == 1:
            return catalog.get(found[0])
    return InstalledApp(entry.window_title, entry.target)


def plan(
    action: Action, config: Config, catalog: AppCatalog = _NO_APPS
) -> list[Step]:
    """Convert a validated Action into a step-by-step execution plan."""
    sure = "sure" in action.args
    if action.kind is ActionType.OPEN_APP:
        app_name = action.args["app"]
        app_entry = config.apps.get(app_name)
        if app_entry is not None:
            return [Launch(app_entry.target), WaitForeground(app_entry.window_title)]
        installed = catalog.get(app_name)
        if installed is None:
            raise ExecError(f"app not allowed: {app_name}")
        return [LaunchInstalled(installed), WaitForApp(installed)]

    if action.kind is ActionType.SWITCH_APP:
        app = resolve_app(action.args["app"], config, catalog)
        if app is None:
            raise ExecError(f"app not allowed: {action.args['app']}")
        return [SwitchToApp(app), WaitForApp(app)]

    if action.kind is ActionType.CLOSE_APP:
        app = resolve_app(action.args["app"], config, catalog)
        if app is None:
            raise ExecError(f"app not allowed: {action.args['app']}")
        return [CloseApp(app)]

    if action.kind is ActionType.NEW_TAB:
        return [RequireBrowser(), Hotkey(("ctrl", "t"))]

    if action.kind is ActionType.CLOSE_TAB:
        return [RequireBrowser(), Hotkey(("ctrl", "w"))]

    if action.kind is ActionType.TYPE_TEXT:
        typing: list[Step] = [RequireAnyWindow(), TypeText(action.args["text"])]
        if "app" not in action.args:
            return typing
        app = resolve_app(action.args["app"], config, catalog)
        if app is None:
            raise ExecError(f"app not allowed: {action.args['app']}")
        return [FrontOrOpen(app), WaitForApp(app), *typing]

    if action.kind is ActionType.TYPE_IN_BOX:
        return [
            RequireAnyWindow(),
            TypeInBox(action.args.get("box", ""), action.args["text"]),
        ]

    if action.kind is ActionType.SEARCH_YOUTUBE:
        encoded_query = urllib.parse.quote_plus(action.args["query"])
        url = f"https://www.youtube.com/results?search_query={encoded_query}"
        return [SearchHere(action.args["query"], "youtube.com", url)]

    if action.kind is ActionType.WEB_SEARCH:
        encoded_query = urllib.parse.quote_plus(action.args["query"])
        url = f"https://www.google.com/search?q={encoded_query}"
        if action.args.get("scope") == "here":
            return [SearchHere(action.args["query"], "", url)]
        return [OpenUrl(url)]

    if action.kind is ActionType.OPEN_SITE:
        site = action.args["site"]
        if site not in config.sites:
            raise ExecError(f"site not allowed: {site}")
        return [OpenUrl(config.sites[site])]

    if action.kind is ActionType.VOLUME:
        change = action.args["change"]
        if change == "mute":
            return [Hotkey(("media_volume_mute",))]
        return [Hotkey((_VOLUME_KEYS[change],))] * _VOLUME_TAPS

    if action.kind is ActionType.MEDIA:
        return [Hotkey((_MEDIA_KEYS[action.args["control"]],))]

    if action.kind is ActionType.SCROLL:
        return [RequireAnyWindow(), Hotkey(_SCROLL_KEYS[action.args["direction"]])]

    if action.kind is ActionType.CLICK:
        return [
            ClickOn(
                action.args["target"],
                action.args.get("how", ""),
                int(action.args.get("nth", "0")),
                sure,
            )
        ]

    if action.kind is ActionType.NUMBERS:
        return [ShowNumbers(action.args["command"] == "show")]

    if action.kind is ActionType.NAVIGATE:
        return [
            RequireBrowser(files=action.args["where"] in ("back", "forward", "refresh")),
            Hotkey(_NAVIGATE_KEYS[action.args["where"]]),
        ]

    if action.kind is ActionType.ZOOM:
        return [RequireAnyWindow(), Hotkey(_ZOOM_KEYS[action.args["change"]])]

    if action.kind is ActionType.PRESS_KEY:
        times = int(action.args.get("times", "1"))
        return [RequireAnyWindow(), *[Hotkey((action.args["key"],), sure)] * times]

    if action.kind is ActionType.EDIT:
        return [RequireAnyWindow(), Hotkey(_EDIT_KEYS[action.args["command"]], sure)]

    if action.kind is ActionType.WINDOW:
        command = action.args["command"]
        if command == "show_desktop":
            return [Hotkey(("win", "d"))]
        if command == "switch":
            return [Hotkey(("alt", "tab"))]
        if command in ("left", "right"):
            return [RequireOpenWindow(), WindowCommand(command)]
        if command == "close":
            return [RequireClosableWindow(), WindowCommand("close")]
        return [WindowCommand(command)]

    if action.kind is ActionType.SCREENSHOT:
        return [Hotkey(("win", "print_screen"))]

    if action.kind is ActionType.LOCK_PC:
        return [LockPC()]

    return []


class OSBackend(Protocol):
    """Abstract OS interaction backend for executing planned steps."""

    def launch(self, target: str) -> None: ...

    def hotkey(self, *keys: str) -> None: ...

    def type_text(self, text: str) -> None: ...

    def open_url(self, url: str) -> None: ...

    def window(self, command: str) -> None: ...

    def lock(self) -> None: ...

    def launch_installed(self, app: InstalledApp) -> None: ...

    def app_windows(self, app: InstalledApp) -> list[WindowInfo]: ...

    def app_in_front(self, app: InstalledApp) -> bool: ...

    def close_window(self, handle: int) -> None: ...

    def bring_to_front(self, handle: int) -> None: ...

    def foreground_window(self) -> int: ...

    def page_address(self) -> str: ...

    def text_boxes(self) -> list[TextBox]: ...

    def focus_box(self, key: int) -> None: ...

    def box_has_focus(self, key: int) -> bool: ...

    def box_shows(self, key: int, text: str) -> bool | None: ...

    def focus_shows(self, text: str) -> bool | None: ...

    def targets(self, *, words: bool = False) -> list[Target]: ...

    def window_state(self, handle: int) -> str: ...

    def click(self, target: Target, how: str) -> str: ...

    def focused(self) -> Target | None: ...

    def more_about(self, target: Target) -> Target: ...

    def foreground_title(self) -> str: ...

    def foreground_process(self) -> str: ...

    def foreground_class(self) -> str: ...


@dataclass(frozen=True)
class ExecResult:
    """Immutable result of running an Action through Executor."""

    status: str
    plan: list[Step]
    steps_run: int
    detail: str


class Executor:
    """Executes Action plans through a swappable OSBackend with safety guards."""

    def __init__(
        self,
        backend: OSBackend,
        config: Config,
        cancel_event: threading.Event,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        catalog: AppCatalog = _NO_APPS,
        on_control: Callable[[Action], None] = lambda _action: None,
    ) -> None:
        """on_control is called right before an action really touches the PC."""
        self._on_control = on_control
        self._catalog = catalog
        self._backend = backend
        self._config = config
        self._cancel_event = cancel_event
        self._sleep = sleep
        self._clock = clock
        self.on_numbers: Callable[[list[Mark]], None] | None = None  # Draws the numbers.
        self._numbered: list[Target] = []
        self._numbers_until = 0.0
        self._numbers_window = 0
        self._asked: tuple[ClickOn, Target, int] | None = None
        self._key_asked: tuple[tuple[str, ...], int, tuple[str, str]] | None = None
        self._careful = False
        self._acted_at = -math.inf
        self._awake: dict[int, tuple[float, float]] = {}  # Window: first and last look.
        self._ahead: tuple[int, float, list[Target]] | None = None
        self._front_before = 0  # The window in front when an app was started.
        self._started_at = -math.inf
        self._was_in_front = False  # This app was in front before it was started again.
        self._new_window = False  # Nothing has been typed into it yet.
        self._save_asked: tuple[InstalledApp, int, int] | None = None

    def window_count(self, name: str) -> int | None:
        """How many windows an app has open. None in practice mode or if unknown."""
        app = resolve_app(name, self._config, self._catalog)
        if app is None or self._config.executor.dry_run or self._is_terminal(app, []):
            return None
        return len(self._backend.app_windows(app))

    def _is_terminal(self, app: InstalledApp, windows: Sequence[WindowInfo]) -> bool:
        blocked = {p.lower() for p in self._config.executor.no_type_processes}
        own_program = app.app_id.lower().rsplit("\\", 1)[-1]
        return own_program in blocked or any(
            w.process in blocked or w.window_class.lower() in _TERMINAL_CLASSES for w in windows
        )

    def _close_app(self, app: InstalledApp) -> tuple[str, str] | None:
        windows = self._backend.app_windows(app)
        if self._is_terminal(app, windows):
            return ("failed", "closing a terminal is blocked")
        if not windows:
            return ("failed", "app is not open")
        # One at a time, so that a question is always about the window in front.
        asked, self._save_asked = self._save_asked, None
        for window in windows:
            if self._cancel_event.is_set():
                return ("cancelled", "cancelled")
            if not self._is_open(app, window.handle):
                continue
            waiting = asked is not None and asked[1] == window.handle
            if not (waiting and self._asks_to_save(window.handle)):
                self._backend.close_window(window.handle)
            failure = self._wait_closed(app, window)
            if failure is not None:
                return failure
        return ("failed", "app is still open") if self._backend.app_windows(app) else None

    def _is_open(self, app: InstalledApp, handle: int) -> bool:
        return any(window.handle == handle for window in self._backend.app_windows(app))

    def _wait_closed(self, app: InstalledApp, window: WindowInfo) -> tuple[str, str] | None:
        """Wait for one window to close, and notice if it asks about unsaved work."""
        handle = window.handle
        began = waited_since = looked_at = self._clock()
        nudged = question = stuck = False
        longest = self._config.executor.focus_timeout_s  # Even if it is busy saving.

        def _over() -> bool:
            nonlocal waited_since, looked_at, nudged, question, stuck
            if not self._is_open(app, handle):
                return True
            now = self._clock()
            state = self._backend.window_state(handle)
            if state == "busy":
                waited_since = now  # Still working on it.
                return False
            if now - looked_at >= _LOOK_AGAIN_S:
                looked_at = now
                if not nudged and self._backend.foreground_window() != handle:
                    nudged = True  # A question may be hidden behind other windows.
                    self._backend.bring_to_front(handle)
                question = self._asks_to_save(handle)
            limit = _NAME_QUESTION_S if state == "asking" else _CLOSE_WAIT_S
            stuck = now - waited_since >= limit or now - began >= longest
            return question or stuck

        outcome = self._poll(_over)
        if outcome == "cancelled":
            return ("cancelled", "cancelled")
        if question:
            front = self._backend.foreground_window()
            self._save_asked = (app, handle, front)
            # A question in a window of its own has a title that names no file.
            title = self._backend.foreground_title() if front == handle else ""
            return ("failed", f"asks to save: {_file_name(title)}")
        if stuck or outcome is not None:
            return ("failed", "app is still open")
        return None

    def _asks_to_save(self, handle: int) -> bool:
        """True if "save your changes?" is open, in the window or in front of it."""
        in_front = self._backend.foreground_window() == handle
        if not in_front and self._backend.window_state(handle) != "asking":
            return False
        names = {normalize(target.name) for target in self._backend.targets()}
        others = SAVE_BUTTONS["save"] | SAVE_BUTTONS["cancel"]
        return bool(names & SAVE_BUTTONS["discard"]) and bool(names & others)

    def answer_save(self, answer: str) -> tuple[str, str]:
        """Press Save, Don't save or Cancel in the question that was found last.

        Returns "done" with "closed" or "open", or what went wrong.
        """
        if self._save_asked is None:
            return ("failed", "screen changed")
        app, handle, front = self._save_asked
        if self._cancel_event.is_set():
            return ("cancelled", "cancelled")
        if self._backend.foreground_window() != front or not self._asks_to_save(handle):
            return ("failed", "screen changed")
        fits = [
            target
            for target in self._backend.targets()
            if normalize(target.name) in SAVE_BUTTONS[answer]
        ]
        if len(fits) != 1:
            return ("failed", "screen changed")
        failure = self._click_target(fits[0], "")
        self._acted_at = clicked_at = self._clock()
        if failure is not None:
            return failure
        if answer == "cancel":
            self._save_asked = None
            return ("done", "open")

        def _settled() -> bool:
            if not self._is_open(app, handle):
                return True
            # The next unsaved file may ask the same question in the same window.
            later = self._clock() - clicked_at >= _LOOK_AGAIN_S * 2
            return later and self._asks_to_save(handle)

        self._poll(_settled, _CLOSE_WAIT_S)
        return ("done", "open" if self._is_open(app, handle) else "closed")

    def _wait_foreground(self, expected_title: str) -> str | None:
        needle = expected_title.lower()
        polls = 0

        def _ready() -> bool:
            nonlocal polls
            polls += 1
            if needle not in self._backend.foreground_title().lower():
                return False
            return self._is_new_window(first_look=polls == 1)

        return self._poll(_ready)

    def _wait_for_app(self, app: InstalledApp) -> tuple[str, str] | None:
        """Wait for an app, and bring it forward if Windows opened it behind others."""
        seen_at: list[float] = []
        nudges = polls = 0

        def _ready() -> bool:
            nonlocal nudges, polls
            polls += 1
            if self._backend.app_in_front(app):
                return self._is_new_window(first_look=polls == 1)
            windows = self._backend.app_windows(app)
            if not windows:
                return False
            if not seen_at:
                seen_at.append(self._clock())
            hidden_for = self._clock() - seen_at[0]
            if hidden_for >= _BEHIND_WAIT_S:
                return True
            if hidden_for >= _NUDGE_AFTER_S * (nudges + 1):
                nudges += 1
                self._backend.bring_to_front(windows[0].handle)
            return False

        outcome = self._poll(_ready)
        if outcome is not None:
            return ("cancelled" if outcome == "cancelled" else "failed", outcome)
        if not self._backend.app_in_front(app):
            return ("failed", "app is behind")
        self._new_window = True
        return None

    def _started(self) -> None:
        """Remember what was in front before an app opens its window."""
        self._front_before = self._backend.foreground_window()
        self._started_at = self._clock()

    def _is_new_window(self, *, first_look: bool) -> bool:
        """False while an older window of the same app may still be the one in front."""
        if first_look:
            self._was_in_front = self._backend.foreground_window() == self._front_before
        same = self._was_in_front and (
            self._backend.foreground_window() == self._front_before
        )
        return not same or self._clock() - self._started_at >= _NEW_WINDOW_S

    def _site_in_front(self) -> str:
        """The known site shown in the browser, such as "youtube.com", or ''."""
        proc = self._backend.foreground_process().strip().lower()
        if proc not in {p.lower() for p in self._config.executor.browser_processes}:
            return ""
        address = self._backend.page_address().strip()
        if not address:
            return ""
        full = address if "://" in address else f"https://{address}"
        try:
            host = urllib.parse.urlsplit(full).hostname or ""
        except ValueError:
            return ""
        host = host.removeprefix("www.").removeprefix("m.")
        return host if host in _SITE_SEARCH else ""

    def _search_here(self, step: SearchHere) -> tuple[str, str] | None:
        site = self._site_in_front()
        if site and step.site in ("", site):
            target = _SITE_SEARCH[site] + urllib.parse.quote_plus(step.query)
            failure = self._type_in_box(TypeInBox("address", target))
            if failure is None:
                # The browser may have added an older address after the typed one.
                self._backend.hotkey("delete")
                self._backend.hotkey("enter")
                return None
            if failure[1] not in ("no such box", "box not ready"):
                return failure
        self._backend.open_url(step.otherwise)
        return None

    def _type_in_box(self, step: TypeInBox) -> tuple[str, str] | None:
        fits: list[TextBox] = []

        settle_until = self._clock() + _PAGE_SETTLE_S

        def _found() -> bool:
            fits[:] = pick_boxes(self._backend.text_boxes(), step.box)
            if fits and all(box.is_address for box in fits) and step.box != "address":
                # A new page shows its own boxes a moment later than the address bar,
                # which is called "Address and search bar" and so fits "search" too.
                return self._clock() >= settle_until
            return bool(fits)

        if self._poll(_found, self._patience()) == "cancelled":
            return ("cancelled", "cancelled")
        if not fits:
            return ("failed", "no such box")
        if len(fits) > 1:
            names = dict.fromkeys(box.name.strip()[:_MAX_BOX_NAME] for box in fits)
            names.pop("", None)
            return ("failed", f"several boxes: {', '.join(list(names)[:3])}")
        box = fits[0]
        if box.is_password:
            return ("failed", "password box")

        window = self._backend.foreground_window()
        if not box.focused:
            self._backend.focus_box(box.key)
        outcome = self._poll(lambda: self._backend.box_has_focus(box.key), _FOCUS_WAIT_S)
        if outcome is not None:
            return ("cancelled" if outcome == "cancelled" else "failed", "box not ready")
        if box.is_address or is_search_box(box):
            self._backend.hotkey("ctrl", "a")  # A new search replaces the old one.
        elif not box.focused:
            self._backend.hotkey("ctrl", "end")  # Elsewhere, add to what is there.

        failure = self._type_chunked(step.text, window)
        if failure is not None:
            return failure
        self._poll(
            lambda: self._backend.box_shows(box.key, step.text) is True, _CONFIRM_WAIT_S
        )
        if self._backend.box_shows(box.key, step.text) is not True:
            return ("failed", "text not confirmed")
        return None

    def _poll(
        self, is_done: Callable[[], bool], timeout_s: float | None = None
    ) -> str | None:
        if timeout_s is None:
            timeout_s = self._config.executor.focus_timeout_s
        interval_s = self._config.executor.poll_interval_ms / 1000.0
        deadline = self._clock() + timeout_s
        max_polls = max(1, math.ceil(timeout_s / interval_s) + 2)

        for _ in range(max_polls):
            if self._cancel_event.is_set():
                return "cancelled"
            if is_done():
                return None
            now = self._clock()
            remaining = deadline - now
            if remaining <= 1e-9:
                return "focus timeout"
            self._sleep(min(interval_s, remaining))

        return "focus timeout"

    @property
    def choosing(self) -> bool:
        """True while numbers are on the screen, so a number alone is a command."""
        return bool(self._numbered) and self._clock() < self._numbers_until

    def forget_numbers(self) -> None:
        """Take the numbers off the screen."""
        if self._numbered and self.on_numbers is not None:
            self.on_numbers([])
        self._numbered = []

    def _number_these(self, targets: list[Target]) -> None:
        self._numbered = targets[:MAX_NUMBERS]
        self._numbers_until = self._clock() + NUMBERS_S
        self._numbers_window = self._backend.foreground_window()
        if self.on_numbers is not None:
            marks = [(n, t.rect[0], t.rect[1]) for n, t in enumerate(self._numbered, start=1)]
            self.on_numbers(marks)

    def _in_terminal(self, proc: str | None = None) -> bool:
        """True for a terminal or the Run box: there, text can run as a command."""
        if proc is None:
            proc = self._backend.foreground_process().strip().lower()
        if proc in {p.lower() for p in self._config.executor.no_type_processes}:
            return True
        kind = self._backend.foreground_class().lower()
        return kind in _TERMINAL_CLASSES or (kind == _DIALOG_CLASS and proc == "explorer.exe")

    def look_ahead(self) -> None:
        """Look at the window in front while the user is still talking.

        A long page takes up to a second to read, and a browser first has to wake up.
        """
        if self._config.executor.dry_run:
            return
        self._ahead = None
        try:
            if self._in_terminal():
                return
            window = self._backend.foreground_window()
            self._patience()
            self._ahead = (window, self._clock(), self._backend.targets())
        except Exception:  # noqa: BLE001 - the command itself will report what is wrong
            return

    def _patience(self) -> float:
        """How long something may still take to appear in the window in front."""
        now = self._clock()
        wait = max(_CALM_WAIT_S, self._acted_at + _LOADING_S - now)
        proc = self._backend.foreground_process().strip().lower()
        if proc in {p.lower() for p in self._config.executor.browser_processes}:
            window = self._backend.foreground_window()
            first, last = self._awake.get(window, (now, now))
            if now - last > _ASLEEP_AFTER_S:
                first = now
            self._awake[window] = (first, now)
            wait = max(wait, first + _WAKE_S - now)
        return wait

    def _show_numbers(self) -> tuple[str, str] | None:
        self.forget_numbers()
        if self.on_numbers is None:
            return ("failed", "numbers need the bar")
        if self._in_terminal():
            return ("failed", "clicking in a terminal is blocked")
        found: list[Target] = []

        def _any() -> bool:
            found[:] = merge_same(self._backend.targets())
            return bool(found)

        if self._poll(_any, self._patience()) == "cancelled":
            return ("cancelled", "cancelled")
        if not found:
            return ("failed", "nothing to click")
        self._number_these(found)
        return ("choose", str(len(self._numbered)))

    def _find_target(self, step: ClickOn) -> tuple[list[Target], bool] | None:
        """Look for a name until it appears. None if Esc was pressed."""
        ahead, self._ahead = self._ahead, None
        early: list[Target] | None = None
        if ahead and ahead[0] == self._backend.foreground_window():
            age = self._clock() - ahead[1]
            fits, sure = pick_targets(ahead[2], step.name)
            if len(fits) == 1 and sure and not step.nth and age <= _FRESH_S:
                return fits, True
            early = ahead[2] if age <= _JUST_SEEN_S else None

        best: list[Target] = []
        exact = False
        started = self._clock()
        patience = self._patience()
        alike_after = _ALIKE_WAIT_S if patience > _CALM_WAIT_S else 0.0

        def _found() -> bool:
            nonlocal best, exact, early
            for words in (False, True):  # Real buttons first, then plain text.
                seen = None if words else early
                early = None
                if seen is None:
                    seen = self._backend.targets(words=words)
                fits, sure = pick_targets(seen, step.name)
                if fits and sure:
                    best, exact = fits, True
                    return True
                if fits and not best:
                    best = fits
            return bool(best) and self._clock() - started >= alike_after

        if self._poll(_found, patience) == "cancelled":
            return None
        return best, exact

    def _click_on(
        self, step: ClickOn, *, may_retry: bool = True
    ) -> tuple[str, str] | None:
        if self._in_terminal():
            return ("failed", "clicking in a terminal is blocked")
        window = self._backend.foreground_window()
        if step.sure:
            asked, self._asked = self._asked, None
            if asked is None or replace(asked[0], sure=True) != step or asked[2] != window:
                return ("failed", "screen changed")
            return self._click_target(asked[1], step.how)

        number = chosen_number(step.name) if self.choosing and not step.nth else None
        if number is not None:
            if window != self._numbers_window:
                self.forget_numbers()
                return ("failed", "screen changed")
            if not 1 <= number <= len(self._numbered):
                return ("failed", "no such number")
            target, exact = self._numbered[number - 1], True
        else:
            self.forget_numbers()
            found = self._find_target(step)
            if found is None:
                return ("cancelled", "cancelled")
            fits, exact = found
            if step.nth:
                fits = fits[step.nth - 1 : step.nth]
            if not fits:
                return ("failed", "nothing to click")
            refused = [t for t in fits if danger(t, step.how) == "refuse"]
            if len(fits) > 1 and len(refused) < len(fits):
                if self.on_numbers is None:
                    names = dict.fromkeys(t.name[:_MAX_BOX_NAME] for t in fits if t.name)
                    return ("failed", f"several things: {', '.join(list(names)[:3])}")
                self._number_these(fits)
                return ("choose", str(len(self._numbered)))
            target = fits[0]
        self.forget_numbers()

        risk = self._risk(target, step.how)
        if risk == "refuse":
            return ("failed", f"will not click: {target.name[:_MAX_BOX_NAME]}")
        if risk or not exact:
            self._asked = (step, target, window)
            return ("confirm", target.name[:_MAX_BOX_NAME])
        failure = self._click_target(target, step.how)
        if failure == ("failed", "screen changed") and number is None and may_retry:
            return self._click_on(step, may_retry=False)  # It moved: look once more.
        return failure

    def _risk(self, target: Target, how: str = "") -> str:
        """What a button does, or for "Yes", what it says yes to."""
        if how != "right" and is_agreeing(target):
            around = [text.name for text in self._backend.targets(words=True)]
            return danger_of_yes([self._backend.foreground_title(), *around])
        return danger(self._backend.more_about(target), how)

    def _press(self, step: Hotkey) -> tuple[str, str] | None:
        """Press keys. Enter and space can press a button, send a message or run code."""
        if step.keys not in (("enter",), ("space",)):
            self._backend.hotkey(*step.keys)
            return None
        target = self._backend.focused()
        place = (target.name, target.role) if target is not None else ("", "")
        asked = (step.keys, self._backend.foreground_window(), place)
        if step.sure:
            if asked != self._key_asked:
                return ("failed", "screen changed")
        else:
            on_button = target is not None and target.role != "box"
            risk = self._risk(target) if target is not None and on_button else ""
            if risk == "refuse":
                return ("failed", f"will not click: {place[0][:_MAX_BOX_NAME]}")
            if step.keys == ("space",):
                ask = bool(risk) and place[1] != "area"  # On a page, space only scrolls.
            else:
                ask = bool(risk) or self._enter_may_act(target)
            if ask:
                self._key_asked = asked
                return ("confirm", self._where_enter_goes(place[0] if on_button else ""))
        self._backend.hotkey(*step.keys)
        return None

    def _enter_may_act(self, target: Target | None) -> bool:
        """False only where Enter is known to be harmless."""
        if self._careful:
            return True
        proc = self._backend.foreground_process().strip().lower()
        if proc in {p.lower() for p in self._config.executor.enter_processes}:
            return False
        if proc not in {p.lower() for p in self._config.executor.browser_processes}:
            return True
        if target is None:
            return True
        # In a browser, Enter in a chat box sends the message. A search box is fine.
        return target.role == "box" and not is_search_box(TextBox(0, target.name))

    def _where_enter_goes(self, button: str) -> str:
        if button:
            return f"on {button[:_MAX_BOX_NAME]}"
        program = self._backend.foreground_title().rsplit(" - ", 1)[-1].strip()
        return f"in {program[:_MAX_BOX_NAME]}" if program else ""

    def _click_target(self, target: Target, how: str) -> tuple[str, str] | None:
        if self._cancel_event.is_set():
            return ("cancelled", "cancelled")
        problem = self._backend.click(target, how)
        return ("failed", problem) if problem else None

    def _type_and_check(self, text: str) -> tuple[str, str] | None:
        """Type where the cursor is, and never call garbled text done."""
        if self._new_window:
            # Letters sent too early are lost: "hello world" became "ello world".
            self._new_window = False
            self._poll(lambda: self._backend.focus_shows("") is not None, _CURSOR_WAIT_S)
            self._sleep(_SETTLE_S)
            if self._in_terminal():
                return ("failed", "typing into a terminal is blocked")
        window = self._backend.foreground_window()
        failure = self._type_chunked(text, window)
        if failure is not None:
            return failure
        self._poll(lambda: self._backend.focus_shows(text) is not False, _CONFIRM_WAIT_S)
        if self._backend.focus_shows(text) is False:
            return ("failed", "text not confirmed")
        return None  # Shown, or the app does not let its text be read.

    def _type_chunked(self, text: str, window: int = 0) -> tuple[str, str] | None:
        """Type in small pieces. With a window given, stop if another takes over."""
        if not text:
            return None
        for offset in range(0, len(text), _TYPE_CHUNK_SIZE):
            if offset > 0 and self._cancel_event.is_set():
                return ("cancelled", "cancelled")
            if window and self._backend.foreground_window() != window:
                return ("failed", "window changed")
            self._backend.type_text(text[offset : offset + _TYPE_CHUNK_SIZE])
        return None

    def _run_step(self, step: Step) -> tuple[str, str] | None:
        if isinstance(step, Launch):
            self._started()
            self._backend.launch(step.target)
            return None
        if isinstance(step, Hotkey):
            return self._press(step)
        if isinstance(step, TypeText):
            return self._type_and_check(step.text)
        if isinstance(step, OpenUrl):
            self._backend.open_url(step.url)
            return None
        if isinstance(step, WindowCommand):
            self._backend.window(step.command)
            return None
        if isinstance(step, LaunchInstalled):
            self._started()
            self._backend.launch_installed(step.app)
            return None
        if isinstance(step, FrontOrOpen):
            self._front_before = 0
            if not self._backend.app_in_front(step.app):
                self._started()
                self._backend.launch_installed(step.app)
            return None
        if isinstance(step, SwitchToApp):
            self._front_before = 0
            windows = self._backend.app_windows(step.app)
            if windows:
                self._backend.bring_to_front(windows[0].handle)
            else:
                self._backend.launch_installed(step.app)
            return None
        if isinstance(step, WaitForApp):
            return self._wait_for_app(step.app)
        if isinstance(step, SearchHere):
            return self._search_here(step)
        if isinstance(step, CloseApp):
            return self._close_app(step.app)
        if isinstance(step, TypeInBox):
            return self._type_in_box(step)
        if isinstance(step, LockPC):
            self._backend.lock()
            return None
        if isinstance(step, ClickOn):
            return self._click_on(step)
        if isinstance(step, ShowNumbers):
            return self._show_numbers() if step.on else self.forget_numbers()
        if isinstance(step, RequireOpenWindow):
            title = self._backend.foreground_title().strip().lower()
            desktop = not title or title == _DESKTOP_TITLE
            return ("failed", "no window in focus") if desktop else None
        if isinstance(step, RequireClosableWindow):
            title = self._backend.foreground_title().strip().lower()
            if not title or title == _DESKTOP_TITLE:
                return ("failed", "no window in focus")
            proc = self._backend.foreground_process().strip().lower()
            if not proc or self._in_terminal(proc):
                return ("failed", "closing a terminal is blocked")
            return None
        if isinstance(step, RequireBrowser):
            proc = self._backend.foreground_process().strip().lower()
            allowed = {p.lower() for p in self._config.executor.browser_processes}
            if step.files:
                allowed.add("explorer.exe")
            if not proc or proc not in allowed:
                return ("failed", "no browser in focus")
            return None
        if isinstance(step, RequireAnyWindow):
            title = self._backend.foreground_title()
            if not title.strip():
                return ("failed", "no window in focus")
            proc = self._backend.foreground_process().strip().lower()
            if self._in_terminal(proc):
                return ("failed", "typing into a terminal is blocked")
            return None
        if isinstance(step, WaitForeground):
            outcome = self._wait_foreground(step.title_contains)
            if outcome == "cancelled":
                return ("cancelled", "cancelled")
            if outcome is not None:
                return ("failed", outcome)
            self._new_window = True
            return None
        return ("failed", f"unsupported step: {type(step).__name__}")

    def execute(self, action: Action, *, careful: bool = False) -> ExecResult:
        """Plan and execute an Action safely.

        careful: ask before every Enter. For hands-free use and words that were unclear.
        """
        self._careful = careful
        if action.kind is ActionType.NONE:
            return ExecResult(
                status="skipped",
                plan=[],
                steps_run=0,
                detail=action.args.get("reason", "none"),
            )
        if action.kind in ASSISTANT_KINDS:
            return ExecResult(
                status="skipped",
                plan=[],
                steps_run=0,
                detail="answered by the assistant",
            )

        try:
            steps = plan(action, self._config, self._catalog)
        except ExecError as exc:
            return ExecResult(
                status="failed",
                plan=[],
                steps_run=0,
                detail=str(exc),
            )

        if self._config.executor.dry_run:
            return ExecResult(
                status="dry_run",
                plan=list(steps),
                steps_run=0,
                detail="dry run",
            )

        if action.kind not in (ActionType.CLICK, ActionType.NUMBERS):
            self.forget_numbers()
        if steps and not self._cancel_event.is_set() and action.kind is not ActionType.NUMBERS:
            self._on_control(action)
        steps_run = 0
        for step in steps:
            if self._cancel_event.is_set():
                return ExecResult(
                    status="cancelled",
                    plan=list(steps),
                    steps_run=steps_run,
                    detail="cancelled",
                )
            try:
                failure = self._run_step(step)
            except Exception as exc:  # noqa: BLE001 - backend errors must map to failed ExecResult
                return ExecResult(
                    status="failed",
                    plan=list(steps),
                    steps_run=steps_run,
                    detail=str(exc) or type(exc).__name__,
                )
            if failure is not None:
                status, detail = failure
                return ExecResult(
                    status=status,
                    plan=list(steps),
                    steps_run=steps_run,
                    detail=detail,
                )
            steps_run += 1
            self._acted_at = self._clock()

        return ExecResult(
            status="done",
            plan=list(steps),
            steps_run=steps_run,
            detail="ok",
        )


class _DryRunOnlyBackend:
    def launch(self, target: str) -> None:
        raise AssertionError("dry-run CLI must never call launch")

    def hotkey(self, *keys: str) -> None:
        raise AssertionError("dry-run CLI must never call hotkey")

    def type_text(self, text: str) -> None:
        raise AssertionError("dry-run CLI must never call type_text")

    def open_url(self, url: str) -> None:
        raise AssertionError("dry-run CLI must never call open_url")

    def window(self, command: str) -> None:
        raise AssertionError("dry-run CLI must never call window")

    def lock(self) -> None:
        raise AssertionError("dry-run CLI must never call lock")

    def launch_installed(self, app: InstalledApp) -> None:
        raise AssertionError("dry-run CLI must never call launch_installed")

    def app_windows(self, app: InstalledApp) -> list[WindowInfo]:
        raise AssertionError("dry-run CLI must never call app_windows")

    def app_in_front(self, app: InstalledApp) -> bool:
        raise AssertionError("dry-run CLI must never call app_in_front")

    def close_window(self, handle: int) -> None:
        raise AssertionError("dry-run CLI must never call close_window")

    def bring_to_front(self, handle: int) -> None:
        raise AssertionError("dry-run CLI must never call bring_to_front")

    def page_address(self) -> str:
        raise AssertionError("dry-run CLI must never call page_address")

    def foreground_window(self) -> int:
        raise AssertionError("dry-run CLI must never call foreground_window")

    def text_boxes(self) -> list[TextBox]:
        raise AssertionError("dry-run CLI must never call text_boxes")

    def focus_box(self, key: int) -> None:
        raise AssertionError("dry-run CLI must never call focus_box")

    def box_has_focus(self, key: int) -> bool:
        raise AssertionError("dry-run CLI must never call box_has_focus")

    def box_shows(self, key: int, text: str) -> bool | None:
        raise AssertionError("dry-run CLI must never call box_shows")

    def focus_shows(self, text: str) -> bool | None:
        raise AssertionError("dry-run CLI must never call focus_shows")

    def targets(self, *, words: bool = False) -> list[Target]:
        raise AssertionError("dry-run CLI must never call targets")

    def click(self, target: Target, how: str) -> str:
        raise AssertionError("dry-run CLI must never call click")

    def window_state(self, handle: int) -> str:
        raise AssertionError("dry-run CLI must never call window_state")

    def focused(self) -> Target | None:
        raise AssertionError("dry-run CLI must never call focused")

    def foreground_title(self) -> str:
        raise AssertionError("dry-run CLI must never call foreground_title")

    def foreground_class(self) -> str:
        raise RuntimeError("backend not available")

    def more_about(self, target: Target) -> Target:
        raise RuntimeError("backend not available")

    def foreground_process(self) -> str:
        raise AssertionError("dry-run CLI must never call foreground_process")


def _serialize_plan(steps: Sequence[Step]) -> list[dict[str, object]]:
    return [{"step": type(step).__name__, **asdict(step)} for step in steps]


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint: dry-run by default, or live Windows execution with --live."""
    try:
        return _run_cli(argv)
    except KeyboardInterrupt:
        print("Stopped.", flush=True)
        return 130


def _run_cli(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Route a command and plan or execute it."
    )
    parser.add_argument("text", help="Input command text to route and execute.")
    parser.add_argument(
        "--config",
        type=Path,
        default=Path("config.toml"),
        help="Path to config.toml (default: config.toml).",
    )
    parser.add_argument(
        "--live",
        action="store_true",
        help="Execute live actions on Windows after a 5-second countdown.",
    )
    args = parser.parse_args(argv)

    if args.live and sys.platform != "win32":
        print("Error: --live execution is only supported on Windows.", file=sys.stderr)
        return 1

    loaded = load_config(args.config)
    route_result = RuleRouter().route(args.text)

    if not args.live:
        dry_config = replace(
            loaded,
            executor=replace(loaded.executor, dry_run=True),
        )
        if route_result.action is None:
            output: dict[str, object] = {
                "input": args.text,
                "matched_rule": None,
                "action": None,
                "status": "unmatched",
                "plan": [],
                "detail": "no rule matched",
            }
        else:
            exec_result = Executor(
                backend=_DryRunOnlyBackend(),
                config=dry_config,
                cancel_event=threading.Event(),
            ).execute(route_result.action)
            output = {
                "input": args.text,
                "matched_rule": route_result.matched_rule,
                "action": route_result.action.to_dict(),
                "status": exec_result.status,
                "plan": _serialize_plan(exec_result.plan),
                "detail": exec_result.detail,
            }
        print(json.dumps(output, indent=2))
        return 0

    live_config = replace(
        loaded,
        executor=replace(loaded.executor, dry_run=False),
    )
    if route_result.action is None:
        print(
            json.dumps(
                {
                    "status": "unmatched",
                    "plan": [],
                    "steps_run": 0,
                    "detail": "no rule matched",
                },
                indent=2,
            )
        )
        return 0

    try:
        planned = plan(route_result.action, live_config)
    except ExecError as exc:
        print(
            json.dumps(
                {
                    "status": "failed",
                    "plan": [],
                    "steps_run": 0,
                    "detail": str(exc),
                },
                indent=2,
            )
        )
        return 1

    print(
        json.dumps(
            {
                "action": route_result.action.to_dict(),
                "plan": _serialize_plan(planned),
            },
            indent=2,
        ),
        flush=True,
    )
    print("Click the target window now. Ctrl+C to abort.", flush=True)
    for remaining in range(5, 0, -1):
        print(f"{remaining}...", flush=True)
        time.sleep(1)

    exec_result = Executor(
        backend=WindowsBackend(),
        config=live_config,
        cancel_event=threading.Event(),
    ).execute(route_result.action)
    print(
        json.dumps(
            {
                "status": exec_result.status,
                "plan": _serialize_plan(exec_result.plan),
                "steps_run": exec_result.steps_run,
                "detail": exec_result.detail,
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
