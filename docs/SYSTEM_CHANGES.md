# System Changes

Append-only log of machine-affecting commands (written before execution).

## 2026-12-13 18:20 | T00 | Install Python 3.11 (user scope) via winget
- **Why:** Rule 7 and T00 require Python 3.11 (`py -3.11 -m venv .venv`), which is not installed. Approved via `YES RUN` (Option C).
- **Command:** `winget install -e --id Python.Python.3.11 --scope user`
- **Touches:** User-scoped Python 3.11 installation under `%LOCALAPPDATA%\Programs\Python\Python311` and Windows `py` launcher registration (without changing default Python or PATH).
- **Risk:** med
- **Result:** installed manually by human
- **Undo:** `winget uninstall -e --id Python.Python.3.11`

## 2026-12-13 18:48 | T00 | Create project virtual environment (.venv)
- **Why:** Rule 7 and T00 require an isolated Python 3.11 virtual environment at `<project>\.venv`.
- **Command:** `py -3.11 -m venv .venv`
- **Touches:** `.venv\` directory inside `C:\Users\Heet Patel\Desktop\Ultron` (gitignored).
- **Risk:** low
- **Result:** Created `.venv` with Python 3.11.9; `sys.prefix` verified as `C:\Users\Heet Patel\Desktop\Ultron\.venv`.
- **Undo:** Delete `.venv\` folder (`Remove-Item -Recurse -Force .venv`, only after `YES DELETE` approval).

## 2026-12-13 18:49 | T00 | Install pytest==9.2.0 in .venv
- **Why:** Required dev dependency for T00 test execution (`pytest`).
- **Command:** `.venv\Scripts\python -m pip install pytest==9.2.0`
- **Touches:** `.venv\` packages only.
- **Risk:** low
- **Result:** Installed `pytest-9.2.0` (with transitive dependencies `colorama-0.4.6`, `iniconfig-2.3.1`, `packaging-26.4`, `pluggy-1.7.0`, `pygments-2.21.0`) in `.venv`.
- **Undo:** `.venv\Scripts\python -m pip uninstall -y pytest` (via `pip uninstall pytest`)

## 2026-12-13 18:49 | T00 | Install ruff==0.17.7 in .venv
- **Why:** Required dev dependency for T00 linting (`ruff check .`).
- **Command:** `.venv\Scripts\python -m pip install ruff==0.17.7`
- **Touches:** `.venv\` packages only.
- **Risk:** low
- **Result:** Installed `ruff-0.17.7` in `.venv`.
- **Undo:** `.venv\Scripts\python -m pip uninstall -y ruff` (via `pip uninstall ruff`)

## 2026-12-13 19:07 | T03 | Install ultron in editable mode into .venv
- **Why:** T03 requires running `python -m ultron.router` directly from `.venv` without adding external dependencies.
- **Command:** `.venv\Scripts\python -m pip install -e .`
- **Touches:** `.venv\` packages only (`ultron==0.0.1` editable link).
- **Risk:** low
- **Result:** Installed `ultron==0.0.1` in editable mode pointing to `C:\Users\Heet Patel\Desktop\Ultron` inside `.venv`.
- **Undo:** `.venv\Scripts\python -m pip uninstall -y ultron` (via `pip uninstall ultron`)

## 2026-12-13 19:21 | T05 | Install pywin32==312 in .venv
- **Why:** Approved Windows-only dependency for `WindowsBackend` (`win32gui`, `win32process`, `win32api`, `win32con`).
- **Command:** `.venv\Scripts\python -m pip install pywin32==312`
- **Touches:** `.venv\` packages only.
- **Risk:** low
- **Result:** Installed `pywin32-312` in `.venv`.
- **Undo:** `.venv\Scripts\python -m pip uninstall -y pywin32` (via `pip uninstall pywin32`)

## 2026-12-13 19:21 | T05 | Install pynput==1.8.2 in .venv
- **Why:** Approved Windows-only dependency for `WindowsBackend` Unicode keyboard control (`pynput.keyboard.Controller`).
- **Command:** `.venv\Scripts\python -m pip install pynput==1.8.2`
- **Touches:** `.venv\` packages only.
- **Risk:** low
- **Result:** Installed `pynput-1.8.2` (with transitive dependency `six-1.17.0`) in `.venv`.
- **Undo:** `.venv\Scripts\python -m pip uninstall -y pynput` (via `pip uninstall pynput`)
