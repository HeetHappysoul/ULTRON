"""Closing apps that ask about unsaved work, and typing into the right new window."""

import threading
from dataclasses import replace
from pathlib import Path

import pytest

from fakes import FakeBackend
from ultron.apps import AppCatalog, InstalledApp, WindowInfo
from ultron.assistant import Assistant, read_save_answer
from ultron.config import load_config
from ultron.executor import Executor
from ultron.targets import Target
from ultron.understand import Understander

ROOT = Path(__file__).resolve().parents[1]
CONFIG = load_config(ROOT / "config.toml")
CONFIG = replace(CONFIG, executor=replace(CONFIG.executor, dry_run=False))
CATALOG = AppCatalog([InstalledApp("Notepad", "Microsoft.WindowsNotepad_8wek!App")])
NOTEPAD = r"C:\Program Files\WindowsApps\Notepad\Notepad.exe"


def _button(name: str) -> Target:
    return Target(name, "button", (10, 10, 90, 40))


class Notes(FakeBackend):
    """Notepad windows. Each has a number of tabs with unsaved text."""

    def __init__(self, unsaved: dict[int, list[str]], **more: object) -> None:
        self.unsaved = unsaved
        self.lost: list[str] = []
        self.kept: list[str] = []
        windows = [
            WindowInfo(handle, NOTEPAD, process_id="Microsoft.WindowsNotepad_8wek!App")
            for handle in unsaved
        ]
        super().__init__(windows=windows, **more)
        self.front = next(iter(unsaved))

    def foreground_window(self) -> int:
        return self.front

    def foreground_title(self) -> str:
        tabs = self.unsaved.get(self.front)
        return f"*{tabs[0]} - Notepad" if tabs else "Untitled - Notepad"

    def bring_to_front(self, handle: int) -> None:
        super().bring_to_front(handle)
        self.front = handle

    def _gone(self, handle: int) -> None:
        self.windows = [window for window in self.windows if window.handle != handle]
        self.things = []

    def close_window(self, handle: int) -> None:
        self._record("close_window", handle)
        if self.unsaved[handle]:
            self.front = handle
            self.things = [_button("Save"), _button("Don't save"), _button("Cancel")]
        else:
            self._gone(handle)

    def click(self, target: Target, how: str) -> str:
        self._record("click", target.name, how)
        tabs = self.unsaved[self.front]
        if target.name == "Cancel":
            self.things = []
            return ""
        (self.kept if target.name == "Save" else self.lost).append(tabs.pop(0))
        if not tabs:
            self._gone(self.front)
        return ""


def _ultron(backend: FakeBackend) -> tuple[Assistant, list[float]]:
    now = [0.0]

    def _sleep(seconds: float) -> None:
        now[0] += seconds

    executor = Executor(
        backend, CONFIG, threading.Event(), sleep=_sleep, clock=lambda: now[0], catalog=CATALOG
    )
    return Assistant(CONFIG, executor, catalog=CATALOG, clock=lambda: now[0]), now


def _closing(unsaved: dict[int, list[str]]) -> tuple[Notes, Assistant, list[float]]:
    notes = Notes(unsaved)
    ultron, now = _ultron(notes)
    assert ultron.handle("close notepad").status == "ask"
    return notes, ultron, now


def test_a_save_question_is_noticed_quickly_and_named() -> None:
    notes, ultron, now = _closing({1: ["hello world"]})
    reply = ultron.handle("yes")
    assert reply.status == "save"
    assert "hello world" in reply.text and "don't save" in reply.text
    assert now[0] < 0.6
    assert notes.lost == notes.kept == []


def test_dont_save_closes_and_loses_only_that_text() -> None:
    notes, ultron, _now = _closing({1: ["hello world"]})
    ultron.handle("yes")
    assert ultron.handle("Click on don't save").text == "Notepad is closed."
    assert notes.lost == ["hello world"]


def test_every_unsaved_text_gets_its_own_question() -> None:
    notes, ultron, _now = _closing({1: ["one", "two"], 2: ["three"]})
    assert "one" in ultron.handle("yes").text
    assert "two" in ultron.handle("don't save").text
    assert notes.lost == ["one"]
    assert "three" in ultron.handle("save").text
    assert (notes.lost, notes.kept) == (["one"], ["two"])
    assert "stays open" in ultron.handle("cancel").text
    assert (notes.lost, notes.kept) == (["one"], ["two"])
    assert notes.unsaved[2] == ["three"]


def test_other_windows_are_left_alone_while_one_is_asking() -> None:
    notes, ultron, _now = _closing({1: ["one"], 2: []})
    ultron.handle("yes")
    assert [args for name, args in notes.calls if name == "close_window"] == [(1,)]


@pytest.mark.parametrize("answer", ["yes", "no", "okay", "blue bananas", "don't"])
def test_an_unclear_answer_never_loses_text(answer: str) -> None:
    notes, ultron, _now = _closing({1: ["one"]})
    ultron.handle("yes")
    assert ultron.handle(answer).status == "save"
    assert notes.lost == notes.kept == []


def test_a_late_answer_is_not_taken_as_one() -> None:
    notes, ultron, now = _closing({1: ["one"]})
    ultron.handle("yes")
    now[0] += 30
    ultron.handle("don't save")
    assert notes.lost == []


def test_nothing_is_clicked_if_another_window_took_over() -> None:
    notes, ultron, _now = _closing({1: ["one"], 2: ["two"]})
    ultron.handle("yes")
    notes.front = 2
    assert "changed" in ultron.handle("don't save").text
    assert notes.lost == []


def test_dont_save_without_that_question_still_asks_first() -> None:
    notes = Notes({1: ["one"]})
    notes.close_window(1)
    ultron, _now = _ultron(notes)
    reply = ultron.handle("click on don't save")
    assert reply.text == "Should I click Don't save? What isn't saved will be lost."
    assert notes.lost == []


@pytest.mark.parametrize(
    ("said", "answer"),
    [
        ("Save.", "save"),
        ("Yes, save it please", "save"),
        ("Don't save.", "discard"),
        ("Click on don't save", "discard"),
        ("No, don't save the changes", "discard"),
        ("Don't say,", "discard"),
        ("Cancel", "cancel"),
        ("don't say that", ""),
        ("don't", ""),
        ("no", ""),
        ("don't close it", ""),
        ("save the world", ""),
    ],
)
def test_save_answers(said: str, answer: str) -> None:
    assert read_save_answer(said) == answer


@pytest.mark.parametrize(
    ("said", "status", "args"),
    [
        ("Write how are you in Notepad.", "ok", [{"text": "how are you", "app": "notepad"}]),
        ("Write hello in the notepad please", "ok", [{"text": "hello", "app": "notepad"}]),
        ("Write, how are you?", "ok", [{"text": "how are you?"}]),
        ("Right, how are you?", "ask", [{"text": "how are you?"}]),
        ("type see you in chrome", "ok", [{"text": "see you in chrome"}]),
        ("Gatorade of Notepad", "ask", [{"app": "notepad"}]),
        ("Get rid of Notepad", "ask", [{"app": "notepad"}]),
        ("write to mum about the party", "unknown", []),
        ("write a poem about rain", "unknown", []),
        ("don't write hello in notepad", "refused", []),
    ],
)
def test_wordings_from_the_live_log(said: str, status: str, args: list[dict[str, str]]) -> None:
    meant = Understander.from_config(CONFIG, CATALOG).understand(said)
    assert meant.status == status
    assert [dict(action.args) for action in meant.actions] == args


class Slow(FakeBackend):
    """A new window whose text area needs a moment. Letters sent before are lost."""

    ready_after = 6

    def focus_shows(self, text: str) -> bool | None:
        self.ready_after -= 1
        return None if self.ready_after > 0 else super().focus_shows(text)

    def type_text(self, text: str) -> None:
        super().type_text(text if self.ready_after <= 0 else text[1:])


def test_typing_waits_for_the_text_area() -> None:
    backend = Slow(titles=["Untitled - Notepad"], processes=["notepad.exe"])
    ultron, now = _ultron(backend)
    assert "Typed: hello world" in ultron.handle("open notepad and write hello world").text
    assert now[0] < 1.5


def test_typing_goes_into_the_new_window_not_the_old_one() -> None:
    """Notepad was already in front, with somebody's notes in it."""
    typed_in: list[int] = []

    class Two(FakeBackend):
        looks = 0

        def foreground_window(self) -> int:
            if any(name == "launch" for name, _args in self.calls):
                self.looks += 1
            return 1 if self.looks < 5 else 2  # The new window takes a moment.

        def type_text(self, text: str) -> None:
            typed_in.append(self.foreground_window())
            super().type_text(text)

    ultron, _now = _ultron(Two(titles=["Notes - Notepad"], processes=["notepad.exe"]))
    ultron.handle("open notepad and write hello")
    assert set(typed_in) == {2}


def test_write_in_notepad_uses_the_open_one_in_front() -> None:
    notes = Notes({1: []}, processes=["notepad.exe"])
    ultron, _now = _ultron(notes)
    assert "Typed in Notepad: how are you" in ultron.handle("Write how are you in Notepad").text
    assert not any(name.startswith("launch") for name, _args in notes.calls)
