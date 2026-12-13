# Decisions

## 2026-12-13 | T00 | src layout and pytest pythonpath
- **Choice:** Use `src/` layout (`src/ultron/__init__.py`) with `[tool.pytest.ini_options] pythonpath = ["src"]` and `[project.optional-dependencies] dev` containing only `pytest==9.2.0` and `ruff==0.17.7`.
- **Why:** Keeps `.venv` minimal (only `pytest` and `ruff` plus their transitive dependencies) without needing an editable install (`pip install -e .`) locally, while still supporting `pip install -e ".[dev]"` in CI via `[build-system]` (`setuptools`).

## 2026-12-13 | T00 | Python 3.11 alongside existing Python 3.14
- **Choice:** Keep Python 3.14 as the user's default `py` runtime and PATH entry, and target Python 3.11 explicitly via `py -3.11 -m venv .venv`.
- **Why:** Preserves the user's existing global Python environment while satisfying T00 and Rule 7 isolation.
