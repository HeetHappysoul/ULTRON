import sys

import pytest

from ultron.win_backend import WindowsBackend


def test_windows_backend_refuses_non_windows_init(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    with pytest.raises(RuntimeError, match="only supported on Windows"):
        WindowsBackend()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_windows_backend_foreground_queries_are_read_only_strings() -> None:
    backend = WindowsBackend()
    title = backend.foreground_title()
    proc = backend.foreground_process()
    assert isinstance(title, str)
    assert isinstance(proc, str)
    if proc:
        assert proc == proc.lower()
        assert proc.endswith(".exe")
