# Decisions

## 2026-12-13 | T00 | src layout and pytest pythonpath
- **Choice:** Use `src/` layout (`src/ultron/__init__.py`) with `[tool.pytest.ini_options] pythonpath = ["src"]` and `[project.optional-dependencies] dev` containing only `pytest==9.2.0` and `ruff==0.17.7`.
- **Why:** Keeps `.venv` minimal (only `pytest` and `ruff` plus their transitive dependencies) without needing an editable install (`pip install -e .`) locally, while still supporting `pip install -e ".[dev]"` in CI via `[build-system]` (`setuptools`).

## 2026-12-13 | T00 | Python 3.11 alongside existing Python 3.14
- **Choice:** Keep Python 3.14 as the user's default `py` runtime and PATH entry, and target Python 3.11 explicitly via `py -3.11 -m venv .venv`.
- **Why:** Preserves the user's existing global Python environment while satisfying T00 and Rule 7 isolation.

## 2026-12-13 | T01 | Config validation and logging handler preservation
- **Choice:** Reject missing required sections/keys and empty/whitespace-only string values with `ConfigError` alongside unknown sections/keys, wrong types, and invalid `log_level`.
- **Why:** Prevents silent runtime failures downstream from blank `log_dir` or `latency_file` values.
- **Choice:** `setup_logging()` sets the root logger level and only attaches a `StreamHandler` when `type(h) is logging.StreamHandler` is absent.
- **Why:** Avoids duplicate console handlers on repeated calls and avoids removing pytest's `caplog` handler during tests.

## 2026-12-13 | T02 | Control-character validation and safe_parse sanitization
- **Choice:** Check for control characters (`Cc`, `Zl`, `Zp`) before stripping whitespace, and apply the check uniformly across all string arguments (`app`, `text`, `query`, `reason`).
- **Why:** Prevents trailing newlines (`"hello\n"`) from being silently stripped away before validation.
- **Choice:** Sanitize and truncate `safe_parse` error reasons to `<= 200` characters (`"invalid: ..."`) without control characters.
- **Why:** Guarantees fallback `Action(ActionType.NONE)` objects are always valid and round-trip cleanly through `parse_action(action.to_dict())`.
