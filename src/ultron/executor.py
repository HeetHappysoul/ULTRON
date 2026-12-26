import argparse
import json
import math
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
from ultron.boxes import TextBox, is_search_box, pick_boxes
from ultron.config import Config, load_config
from ultron.router import RuleRouter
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


@dataclass(frozen=True)
class RequireAnyWindow:
    """Verify some non-empty window title is currently in focus."""


@dataclass(frozen=True)
class RequireClosableWindow:
    """Verify the window in focus is a normal app: not the desktop, not a terminal."""


@dataclass(frozen=True)
class Hotkey:
    """Press a chord of keys."""

    keys: tuple[str, ...]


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
    """Minimize, maximize or politely close the window in focus."""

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
class LockPC:
    """Show the Windows lock screen."""


Step = (
    Launch
    | WaitForeground
    | RequireBrowser
    | RequireAnyWindow
    | Hotkey
    | TypeText
    | OpenUrl
    | RequireClosableWindow
    | WindowCommand
    | LockPC
    | LaunchInstalled
    | WaitForApp
    | CloseApp
    | SwitchToApp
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
_BOX_WAIT_S = 2.0  # A page that is still loading gets this long to show its boxes.
_FOCUS_WAIT_S = 1.0
_CONFIRM_WAIT_S = 2.0
_PAGE_SETTLE_S = 1.0
_MAX_BOX_NAME = 40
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
        return [RequireAnyWindow(), TypeText(action.args["text"])]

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
        return [RequireAnyWindow(), Hotkey((f"page_{action.args['direction']}",))]

    if action.kind is ActionType.EDIT:
        return [RequireAnyWindow(), Hotkey(_EDIT_KEYS[action.args["command"]])]

    if action.kind is ActionType.WINDOW:
        command = action.args["command"]
        if command == "show_desktop":
            return [Hotkey(("win", "d"))]
        if command == "switch":
            return [Hotkey(("alt", "tab"))]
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

    def foreground_title(self) -> str: ...

    def foreground_process(self) -> str: ...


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

    def window_count(self, name: str) -> int | None:
        """How many windows an app has open. None in practice mode or if unknown."""
        app = resolve_app(name, self._config, self._catalog)
        if app is None or self._config.executor.dry_run or self._is_terminal(app, []):
            return None
        return len(self._backend.app_windows(app))

    def _is_terminal(self, app: InstalledApp, windows: Sequence[WindowInfo]) -> bool:
        blocked = {p.lower() for p in self._config.executor.no_type_processes}
        own_program = app.app_id.lower().rsplit("\\", 1)[-1]
        return own_program in blocked or any(w.process in blocked for w in windows)

    def _close_app(self, app: InstalledApp) -> tuple[str, str] | None:
        windows = self._backend.app_windows(app)
        if self._is_terminal(app, windows):
            return ("failed", "closing a terminal is blocked")
        if not windows:
            return ("failed", "app is not open")
        for window in windows:
            if self._cancel_event.is_set():
                return ("cancelled", "cancelled")
            self._backend.close_window(window.handle)
        outcome = self._poll(lambda: not self._backend.app_windows(app))
        if outcome == "focus timeout":
            left = self._backend.app_windows(app)
            if left:  # Usually it is asking about unsaved work, maybe behind others.
                self._backend.bring_to_front(left[0].handle)
            return ("failed", "app is still open")
        return ("cancelled", "cancelled") if outcome else None

    def _wait_foreground(self, expected_title: str) -> str | None:
        needle = expected_title.lower()
        return self._poll(lambda: needle in self._backend.foreground_title().lower())

    def _wait_for_app(self, app: InstalledApp) -> tuple[str, str] | None:
        """Wait for an app, and bring it forward if Windows opened it behind others."""
        seen_at: list[float] = []
        nudges = 0

        def _ready() -> bool:
            nonlocal nudges
            if self._backend.app_in_front(app):
                return True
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
        return None if self._backend.app_in_front(app) else ("failed", "app is behind")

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

        if self._poll(_found, _BOX_WAIT_S) == "cancelled":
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

    def _type_and_check(self, text: str) -> tuple[str, str] | None:
        """Type where the cursor is, and never call garbled text done."""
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
            self._backend.launch(step.target)
            return None
        if isinstance(step, Hotkey):
            self._backend.hotkey(*step.keys)
            return None
        if isinstance(step, TypeText):
            return self._type_and_check(step.text)
        if isinstance(step, OpenUrl):
            self._backend.open_url(step.url)
            return None
        if isinstance(step, WindowCommand):
            self._backend.window(step.command)
            return None
        if isinstance(step, LaunchInstalled):
            self._backend.launch_installed(step.app)
            return None
        if isinstance(step, SwitchToApp):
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
        if isinstance(step, RequireClosableWindow):
            title = self._backend.foreground_title().strip().lower()
            if not title or title == _DESKTOP_TITLE:
                return ("failed", "no window in focus")
            proc = self._backend.foreground_process().strip().lower()
            if not proc or proc in {
                p.lower() for p in self._config.executor.no_type_processes
            }:
                return ("failed", "closing a terminal is blocked")
            return None
        if isinstance(step, RequireBrowser):
            proc = self._backend.foreground_process().strip().lower()
            allowed = {p.lower() for p in self._config.executor.browser_processes}
            if not proc or proc not in allowed:
                return ("failed", "no browser in focus")
            return None
        if isinstance(step, RequireAnyWindow):
            title = self._backend.foreground_title()
            if not title.strip():
                return ("failed", "no window in focus")
            proc = self._backend.foreground_process().strip().lower()
            blocked = {p.lower() for p in self._config.executor.no_type_processes}
            if proc and proc in blocked:
                return ("failed", "typing into a terminal is blocked")
            return None
        if isinstance(step, WaitForeground):
            outcome = self._wait_foreground(step.title_contains)
            if outcome == "cancelled":
                return ("cancelled", "cancelled")
            if outcome is not None:
                return ("failed", outcome)
            return None
        return ("failed", f"unsupported step: {type(step).__name__}")

    def execute(self, action: Action) -> ExecResult:
        """Plan and execute an Action safely."""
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

        if steps and not self._cancel_event.is_set():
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

    def foreground_title(self) -> str:
        raise AssertionError("dry-run CLI must never call foreground_title")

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
