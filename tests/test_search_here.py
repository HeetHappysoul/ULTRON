import threading
from dataclasses import replace
from pathlib import Path

import pytest

from fakes import FakeBackend
from ultron.apps import AppCatalog, InstalledApp, WindowInfo
from ultron.assistant import Assistant
from ultron.boxes import TextBox
from ultron.config import load_config
from ultron.executor import Executor

CONFIG = load_config(Path(__file__).resolve().parents[1] / "config.toml")
CATALOG = AppCatalog([InstalledApp("Paint", "Paint!App")])
BAR = TextBox(0, "Address and search bar", is_address=True)
GOOGLE = "https://www.google.com/search?q=lofi+music"


def _say(said: str, **options: object) -> tuple[str, FakeBackend, float]:
    options.setdefault("processes", ["brave.exe"])
    backend = FakeBackend(titles=["Page"], **options)
    config = replace(CONFIG, executor=replace(CONFIG.executor, dry_run=False))
    now = [0.0]

    def _sleep(seconds: float) -> None:
        now[0] += seconds

    executor = Executor(
        backend, config, threading.Event(), sleep=_sleep, clock=lambda: now[0], catalog=CATALOG
    )
    reply = Assistant(config, executor, clock=lambda: now[0], catalog=CATALOG).handle(said)
    return reply.text, backend, now[0]


@pytest.mark.parametrize(
    ("address", "typed"),
    [
        ("youtube.com", "www.youtube.com/results?search_query=lofi+music"),
        ("https://www.youtube.com/watch?v=1", "www.youtube.com/results?search_query=lofi+music"),
        ("github.com/me/repo", "github.com/search?q=lofi+music"),
    ],
)
def test_search_uses_the_site_in_front_and_the_same_tab(address: str, typed: str) -> None:
    text, backend, _time = _say("search for lofi music", address=address, boxes=[BAR])
    assert text == "Here are the results for lofi music."
    assert "".join(args[0] for name, args in backend.calls if name == "type_text") == typed
    assert backend.calls[-1] == ("hotkey", ("enter",))
    assert "open_url" not in [name for name, _args in backend.calls]


@pytest.mark.parametrize(
    ("said", "options"),
    [
        ("search for lofi music", {"address": "example.com", "boxes": [BAR]}),
        ("search for lofi music", {"address": "youtube.com.evil.example", "boxes": [BAR]}),
        ("search for lofi music", {"address": "", "boxes": [BAR]}),
        ("search for lofi music", {"address": "youtube.com", "processes": ["notepad.exe"]}),
        ("search for lofi music", {"address": "youtube.com", "boxes": []}),
        ("google lofi music", {"address": "youtube.com", "boxes": [BAR]}),
        ("search the web for lofi music", {"address": "youtube.com", "boxes": [BAR]}),
        ("search for lofi music on google", {"address": "youtube.com", "boxes": [BAR]}),
    ],
)
def test_other_searches_open_google(said: str, options: dict) -> None:
    _text, backend, _time = _say(said, **options)
    assert backend.calls[-1] == ("open_url", (GOOGLE,))
    assert "type_text" not in [name for name, _args in backend.calls]


def test_searching_youtube_from_another_site_opens_youtube() -> None:
    _text, backend, _time = _say(
        "search youtube for lofi music", address="github.com", boxes=[BAR]
    )
    url = "https://www.youtube.com/results?search_query=lofi+music"
    assert backend.calls[-1] == ("open_url", (url,))


PAINT = WindowInfo(7, process_id="Paint!App")


def test_an_app_that_opens_behind_is_brought_forward() -> None:
    text, backend, seconds = _say("open paint", windows=[PAINT], opens_behind=True)
    assert text == "Paint is open."
    assert ("bring_to_front", (7,)) in backend.calls
    assert seconds < 1


def test_an_app_stuck_behind_is_reported_quickly(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[int] = []
    monkeypatch.setattr(FakeBackend, "bring_to_front", lambda _self, h: calls.append(h))
    text, _backend, seconds = _say("open paint", windows=[PAINT], opens_behind=True)
    assert text == "It's open, but behind another window."
    assert seconds < 2.5
    assert len(calls) <= 3
