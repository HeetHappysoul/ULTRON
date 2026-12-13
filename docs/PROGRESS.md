# Progress Log

## 2026-12-13 | T00 — Repo skeleton
- Switched to branch `task/T00-repo-skeleton`.
- Created `AGENTS.md` (with Rule 7 Python Isolation), `docs/HANDOFF.md`, `docs/PROGRESS.md`, `docs/DECISIONS.md`, and `docs/SYSTEM_CHANGES.md`.
- Added `pyproject.toml` (`ultron` package, `src` layout, Python `>=3.11`, dev deps `pytest==9.2.0` and `ruff==0.17.7` only), `src/ultron/__init__.py` (`__version__ = "0.0.1"`), `tests/test_smoke.py`, `.gitignore`, `README.md` (`Status: T00`), and `.github/workflows/ci.yml`.
- Created local `.venv` via `py -3.11 -m venv .venv` after Python 3.11 was installed by the user, verified `sys.prefix`, and installed `pytest==9.2.0` and `ruff==0.17.7`.
- Verified `.venv\Scripts\python -m ruff check .` and `.venv\Scripts\python -m pytest` both pass locally.
