import argparse
import json
import math
import threading
import time
import urllib.parse
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Protocol

from ultron.actions import Action, ActionType
from ultron.config import Config, load_config
from ultron.router import RuleRouter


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
    """Verify a known browser window is currently in focus."""


@dataclass(frozen=True)
class RequireAnyWindow:
    """Verify some non-empty window title is currently in focus."""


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


Step = (
    Launch
    | WaitForeground
    | RequireBrowser
    | RequireAnyWindow
    | Hotkey
    | TypeText
    | OpenUrl
)


def plan(action: Action, config: Config) -> list[Step]:
    """Convert a validated Action into a step-by-step execution plan."""
    if action.kind is ActionType.OPEN_APP:
        app_name = action.args["app"]
        app_entry = config.apps.get(app_name)
        if app_entry is None:
            raise ExecError(f"app not allowed: {app_name}")
        return [Launch(app_entry.target), WaitForeground(app_entry.window_title)]

    if action.kind is ActionType.NEW_TAB:
        return [RequireBrowser(), Hotkey(("ctrl", "t"))]

    if action.kind is ActionType.CLOSE_TAB:
        return [RequireBrowser(), Hotkey(("ctrl", "w"))]

    if action.kind is ActionType.TYPE_TEXT:
        return [RequireAnyWindow(), TypeText(action.args["text"])]

    if action.kind is ActionType.SEARCH_YOUTUBE:
        encoded_query = urllib.parse.quote_plus(action.args["query"])
        return [
            OpenUrl(f"https://www.youtube.com/results?search_query={encoded_query}")
        ]

    return []


class OSBackend(Protocol):
    """Abstract OS interaction backend for executing planned steps."""

    def launch(self, target: str) -> None: ...

    def hotkey(self, *keys: str) -> None: ...

    def type_text(self, text: str) -> None: ...

    def open_url(self, url: str) -> None: ...

    def foreground_title(self) -> str: ...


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
    ) -> None:
        self._backend = backend
        self._config = config
        self._cancel_event = cancel_event
        self._sleep = sleep
        self._clock = clock

    def _wait_foreground(self, expected_title: str) -> str | None:
        timeout_s = self._config.executor.focus_timeout_s
        interval_s = self._config.executor.poll_interval_ms / 1000.0
        deadline = self._clock() + timeout_s
        max_polls = max(1, math.ceil(timeout_s / interval_s) + 2)
        needle = expected_title.lower()

        for _ in range(max_polls):
            if self._cancel_event.is_set():
                return "cancelled"
            title = self._backend.foreground_title()
            if needle in title.lower():
                return None
            now = self._clock()
            remaining = deadline - now
            if remaining <= 1e-9:
                return "focus timeout"
            self._sleep(min(interval_s, remaining))

        return "focus timeout"

    def _run_step(self, step: Step) -> tuple[str, str] | None:
        if isinstance(step, Launch):
            self._backend.launch(step.target)
            return None
        if isinstance(step, Hotkey):
            self._backend.hotkey(*step.keys)
            return None
        if isinstance(step, TypeText):
            self._backend.type_text(step.text)
            return None
        if isinstance(step, OpenUrl):
            self._backend.open_url(step.url)
            return None
        if isinstance(step, RequireBrowser):
            title = self._backend.foreground_title()
            if not any(
                bt.lower() in title.lower()
                for bt in self._config.executor.browser_titles
            ):
                return ("failed", "no browser in focus")
            return None
        if isinstance(step, RequireAnyWindow):
            title = self._backend.foreground_title()
            if not title.strip():
                return ("failed", "no window in focus")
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

        try:
            steps = plan(action, self._config)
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

    def foreground_title(self) -> str:
        raise AssertionError("dry-run CLI must never call foreground_title")


def main(argv: Sequence[str] | None = None) -> int:
    """Dry-run CLI entrypoint: route text and print the planned steps as JSON."""
    parser = argparse.ArgumentParser(
        description="Route a command and print its dry-run execution plan as JSON."
    )
    parser.add_argument("text", help="Input command text to route and plan.")
    parser.add_argument(
        "--config",
        type=Path,
        default=Path("config.toml"),
        help="Path to config.toml (default: config.toml).",
    )
    args = parser.parse_args(argv)

    loaded = load_config(args.config)
    dry_config = replace(
        loaded,
        executor=replace(loaded.executor, dry_run=True),
    )
    route_result = RuleRouter().route(args.text)

    if route_result.action is None:
        output = {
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
            "plan": [
                {"step": type(step).__name__, **asdict(step)}
                for step in exec_result.plan
            ],
            "detail": exec_result.detail,
        }

    print(json.dumps(output, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
