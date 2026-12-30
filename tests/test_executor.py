import json
import sys
import threading
from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

from fakes import FakeBackend
from ultron.actions import Action, ActionType, parse_action
from ultron.config import (
    AppConfig,
    AppEntry,
    AssistantConfig,
    AudioConfig,
    Config,
    ExecutorConfig,
    STTConfig,
    TelemetryConfig,
    load_config,
)
from ultron.executor import (
    ExecError,
    ExecResult,
    Executor,
    Hotkey,
    Launch,
    RequireAnyWindow,
    RequireBrowser,
    SearchHere,
    TypeText,
    WaitForeground,
    main,
    plan,
)
from ultron.router import DEFAULT_RULES


def _make_config(
    *,
    dry_run: bool = False,
    focus_timeout_s: float = 0.15,
    poll_interval_ms: int = 50,
) -> Config:
    return Config(
        app=AppConfig(log_level="INFO"),
        telemetry=TelemetryConfig(log_dir="logs", latency_file="latency.jsonl"),
        executor=ExecutorConfig(
            dry_run=dry_run,
            focus_timeout_s=focus_timeout_s,
            poll_interval_ms=poll_interval_ms,
            browser_processes=("chrome.exe", "msedge.exe", "brave.exe", "firefox.exe"),
            enter_processes=("notepad.exe",),
            no_type_processes=(
                "windowsterminal.exe",
                "powershell.exe",
                "pwsh.exe",
                "cmd.exe",
                "conhost.exe",
            ),
        ),
        audio=AudioConfig(
            sample_rate=16000,
            channels=1,
            ptt_key="ctrl_r",
            min_duration_s=0.3,
            max_duration_s=15.0,
            beep=True,
            mute_while_talking=True,
        ),
        stt=STTConfig(
            engine="moonshine",
            language="en",
            model_arch="small_streaming",
            models_dir="models",
        ),
        assistant=AssistantConfig(
            match_meaning=False,
            show_bar=False,
            voice_replies=False,
            voice="default",
            voice_rate=0,
            answer_timeout_s=10.0,
            idle_timeout_min=60.0,
        ),
        sites={"github": "https://github.com"},
        apps={
            "chrome": AppEntry(target="chrome", window_title="Google Chrome"),
            "notepad": AppEntry(target="notepad.exe", window_title="Notepad"),
        },
    )


class _FakeClock:
    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def test_plan_for_every_action() -> None:
    cfg = _make_config()
    assert plan(parse_action({"action": "open_app", "app": "notepad"}), cfg) == [
        Launch("notepad.exe"),
        WaitForeground("Notepad"),
    ]
    assert plan(parse_action({"action": "new_tab"}), cfg) == [
        RequireBrowser(),
        Hotkey(("ctrl", "t")),
    ]
    assert plan(parse_action({"action": "close_tab"}), cfg) == [
        RequireBrowser(),
        Hotkey(("ctrl", "w")),
    ]
    assert plan(parse_action({"action": "type_text", "text": "Hello!"}), cfg) == [
        RequireAnyWindow(),
        TypeText("Hello!"),
    ]
    assert plan(
        parse_action({"action": "search_youtube", "query": "lofi & chill"}), cfg
    ) == [
        SearchHere("lofi & chill", "youtube.com", "https://www.youtube.com/results?search_query=lofi+%26+chill"),
    ]
    assert plan(parse_action({"action": "none"}), cfg) == []


def test_unknown_app_raises_exec_error_and_executor_fails() -> None:
    cfg = _make_config()
    action = parse_action({"action": "open_app", "app": "powershell"})
    with pytest.raises(ExecError, match="app not allowed"):
        plan(action, cfg)

    backend = FakeBackend()
    result = Executor(backend, cfg, threading.Event()).execute(action)
    assert isinstance(result, ExecResult)
    assert result.status == "failed"
    assert "app not allowed" in result.detail
    assert backend.calls == []


def test_none_action_is_skipped_without_backend_calls() -> None:
    cfg = _make_config(dry_run=False)
    backend = FakeBackend()
    result = Executor(backend, cfg, threading.Event()).execute(
        Action(kind=ActionType.NONE, args={"reason": "negation"})
    )
    assert result.status == "skipped"
    assert result.plan == []
    assert result.steps_run == 0
    assert result.detail == "negation"
    assert backend.calls == []


def test_dry_run_returns_plan_and_makes_zero_backend_calls() -> None:
    cfg = _make_config(dry_run=True)
    backend = FakeBackend()
    action = parse_action({"action": "close_tab"})
    result = Executor(backend, cfg, threading.Event()).execute(action)
    assert result.status == "dry_run"
    assert result.plan == [RequireBrowser(), Hotkey(("ctrl", "w"))]
    assert result.steps_run == 0
    assert backend.calls == []


def test_exec_result_is_frozen() -> None:
    cfg = _make_config(dry_run=True)
    result = Executor(FakeBackend(), cfg, threading.Event()).execute(
        parse_action({"action": "new_tab"})
    )
    with pytest.raises(FrozenInstanceError):
        result.status = "done"  # type: ignore[misc]


def test_cancel_before_start_leaves_backend_untouched() -> None:
    cfg = _make_config()
    backend = FakeBackend()
    cancel_event = threading.Event()
    cancel_event.set()
    result = Executor(backend, cfg, cancel_event).execute(
        parse_action({"action": "open_app", "app": "chrome"})
    )
    assert result.status == "cancelled"
    assert result.steps_run == 0
    assert backend.calls == []


def test_cancel_mid_plan_stops_remaining_steps() -> None:
    cfg = _make_config()
    cancel_event = threading.Event()

    def on_call(method: str, _args: tuple[object, ...]) -> None:
        if method == "launch":
            cancel_event.set()

    backend = FakeBackend(titles=["Google Chrome"], on_call=on_call)
    result = Executor(backend, cfg, cancel_event).execute(
        parse_action({"action": "open_app", "app": "chrome"})
    )
    assert result.status == "cancelled"
    assert result.steps_run == 1
    assert backend.calls == [("launch", ("chrome",))]


def test_focus_polling_succeeds_on_third_poll() -> None:
    cfg = _make_config(focus_timeout_s=0.25, poll_interval_ms=50)
    clock = _FakeClock()
    backend = FakeBackend(titles=["Desktop", "Starting...", "Untitled - Notepad"])
    result = Executor(
        backend,
        cfg,
        threading.Event(),
        sleep=clock.sleep,
        clock=clock,
    ).execute(parse_action({"action": "open_app", "app": "notepad"}))

    assert result.status == "done"
    assert result.steps_run == 2
    assert backend.calls == [
        ("launch", ("notepad.exe",)),
        ("foreground_title", ()),
        ("foreground_title", ()),
        ("foreground_title", ()),
    ]
    assert len(clock.sleeps) == 2
    assert clock.sleeps == [pytest.approx(0.05), pytest.approx(0.05)]


def test_focus_timeout_fails_after_expected_polls() -> None:
    cfg = _make_config(focus_timeout_s=0.15, poll_interval_ms=50)
    clock = _FakeClock()
    backend = FakeBackend(titles=["Desktop"])
    result = Executor(
        backend,
        cfg,
        threading.Event(),
        sleep=clock.sleep,
        clock=clock,
    ).execute(parse_action({"action": "open_app", "app": "notepad"}))

    assert result.status == "failed"
    assert result.detail == "focus timeout"
    assert result.steps_run == 1
    assert [c[0] for c in backend.calls] == [
        "launch",
        "foreground_title",
        "foreground_title",
        "foreground_title",
        "foreground_title",
    ]
    assert len(clock.sleeps) == 3
    assert sum(clock.sleeps) == pytest.approx(0.15)


def test_require_browser_allows_chrome_exe() -> None:
    cfg = _make_config()
    backend = FakeBackend(
        titles=["New Tab - Google Chrome"],
        processes=["chrome.exe"],
    )
    result = Executor(backend, cfg, threading.Event()).execute(
        parse_action({"action": "new_tab"})
    )
    assert result.status == "done"
    assert result.steps_run == 2
    assert backend.calls == [
        ("foreground_process", ()),
        ("hotkey", ("ctrl", "t")),
    ]


def test_require_browser_blocks_notepad_even_with_brave_in_title() -> None:
    cfg = _make_config()
    backend = FakeBackend(
        titles=["Brave new world.txt - Notepad"],
        processes=["notepad.exe"],
    )
    result = Executor(backend, cfg, threading.Event()).execute(
        parse_action({"action": "close_tab"})
    )
    assert result.status == "failed"
    assert result.detail == "no browser in focus"
    assert result.steps_run == 0
    assert backend.calls == [("foreground_process", ())]


def test_require_any_window_fails_on_empty_title() -> None:
    cfg = _make_config()
    backend = FakeBackend(titles=["   "])
    result = Executor(backend, cfg, threading.Event()).execute(
        parse_action({"action": "type_text", "text": "hello"})
    )
    assert result.status == "failed"
    assert result.detail == "no window in focus"
    assert result.steps_run == 0
    assert backend.calls == [("foreground_title", ())]


def test_require_any_window_blocks_terminal_processes() -> None:
    cfg = _make_config()
    for term_proc in (
        "windowsterminal.exe",
        "powershell.exe",
        "pwsh.exe",
        "cmd.exe",
        "conhost.exe",
    ):
        backend = FakeBackend(titles=["Windows PowerShell"], processes=[term_proc])
        result = Executor(backend, cfg, threading.Event()).execute(
            parse_action({"action": "type_text", "text": "hello"})
        )
        assert result.status == "failed"
        assert result.detail == "typing into a terminal is blocked"
        assert result.steps_run == 0
        assert backend.calls == [
            ("foreground_title", ()),
            ("foreground_process", ()),
        ]


def test_chunked_typing_sends_16_char_chunks() -> None:
    cfg = _make_config()
    text = "0123456789abcdefGHIJKLMNOPQRSTUVwx"  # 34 chars -> 16 + 16 + 2
    backend = FakeBackend(titles=["Untitled - Notepad"], processes=["notepad.exe"])
    result = Executor(backend, cfg, threading.Event()).execute(
        parse_action({"action": "type_text", "text": text})
    )
    assert result.status == "done"
    assert result.steps_run == 2
    assert backend.calls == [
        ("foreground_title", ()),
        ("foreground_process", ()),
        ("type_text", ("0123456789abcdef",)),
        ("type_text", ("GHIJKLMNOPQRSTUV",)),
        ("type_text", ("wx",)),
    ]


def test_chunked_typing_cancel_after_chunk_2_stops_further_chunks() -> None:
    cfg = _make_config()
    cancel_event = threading.Event()
    chunks_seen = 0

    def on_call(method: str, _args: tuple[object, ...]) -> None:
        nonlocal chunks_seen
        if method == "type_text":
            chunks_seen += 1
            if chunks_seen == 2:
                cancel_event.set()

    text = "A" * 16 + "B" * 16 + "C" * 16 + "D" * 5
    backend = FakeBackend(
        titles=["Untitled - Notepad"],
        processes=["notepad.exe"],
        on_call=on_call,
    )
    result = Executor(backend, cfg, cancel_event).execute(
        parse_action({"action": "type_text", "text": text})
    )
    assert result.status == "cancelled"
    assert result.steps_run == 1
    assert backend.calls == [
        ("foreground_title", ()),
        ("foreground_process", ()),
        ("type_text", ("A" * 16,)),
        ("type_text", ("B" * 16,)),
    ]


def test_backend_exception_returns_failed_without_crash() -> None:
    cfg = _make_config()
    backend = FakeBackend(errors={"open_url": OSError("browser launch failed")})
    result = Executor(backend, cfg, threading.Event()).execute(
        parse_action({"action": "search_youtube", "query": "lofi"})
    )
    assert result.status == "failed"
    assert "browser launch failed" in result.detail
    assert result.steps_run == 0


def test_every_default_rule_app_exists_in_config() -> None:
    repo_config = load_config(Path(__file__).resolve().parents[1] / "config.toml")
    rule_apps = {
        rule["app"]
        for rule in DEFAULT_RULES.values()
        if rule.get("action") == "open_app"
    }
    assert rule_apps <= set(repo_config.apps)


def test_cli_prints_dry_run_json(
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo_config = Path(__file__).resolve().parents[1] / "config.toml"
    exit_code = main(["--config", str(repo_config), "close the tab"])
    assert exit_code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "dry_run"
    assert payload["action"] == {"action": "close_tab"}
    assert payload["plan"] == [
        {"step": "RequireBrowser", "files": False},
        {"step": "Hotkey", "keys": ["ctrl", "w"], "sure": False},
    ]


def test_cli_live_refuses_on_non_windows(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    repo_config = Path(__file__).resolve().parents[1] / "config.toml"
    exit_code = main(["--config", str(repo_config), "--live", "close the tab"])
    assert exit_code == 1
    captured = capsys.readouterr()
    assert "only supported on Windows" in captured.err


def _run(payload: dict[str, str], backend: FakeBackend) -> ExecResult:
    executor = Executor(backend, _make_config(), threading.Event())
    return executor.execute(parse_action(payload))


@pytest.mark.parametrize(
    ("payload", "calls"),
    [
        ({"action": "volume", "change": "up"}, [("hotkey", ("media_volume_up",))] * 5),
        ({"action": "volume", "change": "mute"}, [("hotkey", ("media_volume_mute",))]),
        ({"action": "media", "control": "next"}, [("hotkey", ("media_next",))]),
        ({"action": "window", "command": "minimize"}, [("window", ("minimize",))]),
        ({"action": "window", "command": "show_desktop"}, [("hotkey", ("win", "d"))]),
        ({"action": "lock_pc"}, [("lock", ())]),
        ({"action": "open_site", "site": "github"}, [("open_url", ("https://github.com",))]),
        (
            {"action": "web_search", "query": "cats & dogs"},
            [("open_url", ("https://www.google.com/search?q=cats+%26+dogs",))],
        ),
    ],
)
def test_new_actions_reach_the_backend(
    payload: dict[str, str], calls: list[tuple[str, tuple[str, ...]]]
) -> None:
    backend = FakeBackend()
    assert _run(payload, backend).status == "done"
    assert backend.calls == calls


def test_unknown_site_is_refused() -> None:
    backend = FakeBackend()
    result = _run({"action": "open_site", "site": "evil"}, backend)
    assert (result.status, result.detail) == ("failed", "site not allowed: evil")
    assert backend.calls == []


@pytest.mark.parametrize(
    ("title", "process"),
    [
        ("Program Manager", "explorer.exe"),
        ("", ""),
        ("Terminal", "WindowsTerminal.exe"),
        ("Protected", ""),
    ],
)
def test_close_window_refuses_desktop_terminal_and_unknown(title: str, process: str) -> None:
    backend = FakeBackend(titles=[title], processes=[process])
    assert _run({"action": "window", "command": "close"}, backend).status == "failed"
    assert "window" not in [name for name, _args in backend.calls]


@pytest.mark.parametrize("command", ["enter", "paste", "undo"])
def test_edit_keys_are_blocked_in_terminals(command: str) -> None:
    backend = FakeBackend(titles=["PowerShell"], processes=["powershell.exe"])
    assert _run({"action": "edit", "command": command}, backend).status == "failed"
    assert "hotkey" not in [name for name, _args in backend.calls]


def test_assistant_actions_never_reach_the_backend() -> None:
    backend = FakeBackend()
    assert _run({"action": "set_timer", "seconds": "5"}, backend).status == "skipped"
    assert backend.calls == []


@pytest.mark.parametrize(("dry_run", "signals"), [(True, 0), (False, 1)])
def test_control_is_signalled_only_when_the_pc_is_really_used(dry_run: bool, signals: int) -> None:
    seen: list[Action] = []
    backend = FakeBackend()
    executor = Executor(
        backend, _make_config(dry_run=dry_run), threading.Event(), on_control=seen.append
    )
    executor.execute(parse_action({"action": "volume", "change": "up"}))
    executor.execute(Action(kind=ActionType.NONE, args={"reason": "negation"}))
    assert len(seen) == signals
