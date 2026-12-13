# Handoff

- **Current task:** T05 — Windows backend + live CLI
- **Branch:** `task/T05-windows-backend`
- **Done:** Installed `pywin32==312` and `pynput==1.8.2` (`; sys_platform == "win32"`) in `.venv` and `pyproject.toml`; updated `config.toml`/`config.py` to `browser_processes`; implemented `src/ultron/win_backend.py`; updated `src/ultron/executor.py` (`RequireBrowser` process check, 16-char chunked typing, `--live` CLI); updated tests and added `tests/test_win_backend.py`; updated `README.md` (`Status: T05`) and `docs/`; verified `ruff` + `pytest` and pushed `task/T05-windows-backend`.
- **Exact next step:** Human runs live verification checklist; merge `task/T05-windows-backend` into `main` and push `main` upon `APPROVED T05`, or fix on `CHANGES T05: <notes>`.
- **Waiting on:** Review / human live test (`APPROVED T05` or `CHANGES T05: ...`)
- **Open questions:** None
- **Updated:** 2026-12-13 19:26 +05:30
