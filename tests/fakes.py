from collections.abc import Callable, Sequence
from typing import Any


class FakeBackend:
    """In-memory OSBackend test double recording calls and yielding scripted state."""

    def __init__(
        self,
        titles: Sequence[str] = (),
        processes: Sequence[str] = (),
        *,
        errors: dict[str, Exception] | None = None,
        on_call: Callable[[str, tuple[Any, ...]], None] | None = None,
    ) -> None:
        self.calls: list[tuple[str, tuple[Any, ...]]] = []
        self._titles = list(titles)
        self._title_index = 0
        self._processes = list(processes)
        self._process_index = 0
        self._errors = dict(errors or {})
        self._on_call = on_call

    def _record(self, method: str, *args: Any) -> None:
        self.calls.append((method, args))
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

    def open_url(self, url: str) -> None:
        self._record("open_url", url)

    def window(self, command: str) -> None:
        self._record("window", command)

    def lock(self) -> None:
        self._record("lock")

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
