from collections.abc import Callable, Sequence
from typing import Any

from ultron.apps import InstalledApp, WindowInfo, owns_window
from ultron.boxes import TextBox, contains_text
from ultron.targets import Target


class FakeBackend:
    """In-memory OSBackend test double recording calls and yielding scripted state."""

    def __init__(
        self,
        titles: Sequence[str] = (),
        processes: Sequence[str] = (),
        *,
        errors: dict[str, Exception] | None = None,
        on_call: Callable[[str, tuple[Any, ...]], None] | None = None,
        windows: Sequence[WindowInfo] = (),
        stubborn: bool = False,
        boxes: Sequence[TextBox] = (),
        lose_text: bool = False,
        window_ids: Sequence[int] = (1,),
        address: str = "",
        opens_behind: bool = False,
        targets: Sequence[Target] = (),
        texts: Sequence[Target] = (),
        focused: Target | None = None,
        click_problem: str = "",
        state: str = "",
        window_class: str = "",
    ) -> None:
        self.window_class = window_class
        self.windows = list(windows)
        self._stubborn = stubborn
        self._address = address
        self._behind = opens_behind
        self.things = list(targets)
        self.texts = list(texts)
        self._focused = focused
        self._click_problem = click_problem
        self._state = state
        self.boxes = list(boxes)
        self._cursor = next((box.key for box in boxes if box.focused), None)
        self._typed: dict[int | None, str] = {}
        self._lose_text = lose_text
        self._window_ids = list(window_ids)
        self.calls: list[tuple[str, tuple[Any, ...]]] = []
        self._titles = list(titles)
        self._title_index = 0
        self._processes = list(processes)
        self._process_index = 0
        self._errors = dict(errors or {})
        self._on_call = on_call

    def _record(self, method: str, *args: Any) -> None:
        self.calls.append((method, args))
        if method in ("type_text", "click") and len(self._window_ids) > 1:
            self._window_ids.pop(0)  # Another window comes to the front.
        if self._on_call is not None:
            self._on_call(method, args)
        if method in self._errors:
            raise self._errors[method]

    def launch(self, target: str) -> None:
        self._record("launch", target)

    def hotkey(self, *keys: str) -> None:
        self._record("hotkey", *keys)

    def type_text(self, text: str) -> None:
        self._record("type_text", text)
        if not self._lose_text:
            self._typed[self._cursor] = self._typed.get(self._cursor, "") + text

    def open_url(self, url: str) -> None:
        self._record("open_url", url)

    def window(self, command: str) -> None:
        self._record("window", command)

    def lock(self) -> None:
        self._record("lock")

    def launch_installed(self, app: InstalledApp) -> None:
        self._record("launch_installed", app.app_id)

    def app_windows(self, app: InstalledApp) -> list[WindowInfo]:
        return [window for window in self.windows if owns_window(app, window)]

    def app_in_front(self, app: InstalledApp) -> bool:
        return not self._behind and bool(self.windows) and owns_window(app, self.windows[0])

    def bring_to_front(self, handle: int) -> None:
        self._record("bring_to_front", handle)
        self.windows.sort(key=lambda window: window.handle != handle)
        self._behind = False

    def page_address(self) -> str:
        return self._address

    def foreground_window(self) -> int:
        return self._window_ids[0]

    def switch_window(self) -> None:
        """Another window comes to the front."""
        self._window_ids.pop(0)

    def text_boxes(self) -> list[TextBox]:
        return self.boxes

    def focus_box(self, key: int) -> None:
        self._record("focus_box", key)
        self._cursor = key

    def box_has_focus(self, key: int) -> bool:
        return self._cursor == key

    def box_shows(self, key: int, text: str) -> bool | None:
        return contains_text(self._typed.get(key, ""), text)

    def targets(self, *, words: bool = False) -> list[Target]:
        return self.texts if words else self.things

    def click(self, target: Target, how: str) -> str:
        self._record("click", target.name, how)
        return self._click_problem

    def window_state(self, handle: int) -> str:
        return self._state

    def focused(self) -> Target | None:
        return self._focused

    def more_about(self, target: Target) -> Target:
        return target

    def foreground_class(self) -> str:
        return self.window_class

    def focus_shows(self, text: str) -> bool | None:
        return contains_text(self._typed.get(self._cursor, ""), text)

    def close_window(self, handle: int) -> None:
        self._record("close_window", handle)
        if not self._stubborn:
            self.windows = [w for w in self.windows if w.handle != handle]

    def foreground_title(self) -> str:
        self._record("foreground_title")
        if not self._titles:
            return ""
        idx = min(self._title_index, len(self._titles) - 1)
        self._title_index += 1
        return self._titles[idx]

    def foreground_process(self) -> str:
        self._record("foreground_process")
        if not self._processes:
            return ""
        idx = min(self._process_index, len(self._processes) - 1)
        self._process_index += 1
        return self._processes[idx]
