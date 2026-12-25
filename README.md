# ULTRON

A Windows 11 desktop assistant in Python that turns plain-English commands into safe, checked desktop actions. It is for people who want voice control of their PC without sending audio to a cloud service.

**Status: in progress (T06).** On this branch you can type a command and see or run its plan, and record push-to-talk audio. Speech-to-text is not merged yet, so you can't control the PC by voice today.

[![CI](https://github.com/HeetHappysoul/ULTRON/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/HeetHappysoul/ULTRON/actions/workflows/ci.yml)

## Demo

> **Demo not recorded yet.** A short screen recording will go here.

This is real output from the dry-run command, which plans an action without touching the PC:

```text
> python -m ultron.executor "search youtube for lofi & chill"
{
  "input": "search youtube for lofi & chill",
  "matched_rule": "search youtube for <query>",
  "action": {
    "action": "search_youtube",
    "query": "lofi & chill"
  },
  "status": "dry_run",
  "plan": [
    {
      "step": "OpenUrl",
      "url": "https://www.youtube.com/results?search_query=lofi+%26+chill"
    }
  ],
  "detail": "dry run"
}
```

## Why I built it

A program that presses keys for you can do real damage if it mishears a command or acts on the wrong window. ULTRON treats that as the main problem: every command must match a known rule, pass strict validation and become a visible plan before anything runs. The speech step is designed to run on the CPU, which leaves the GPU free for local AI models later.

## How it works

```mermaid
flowchart LR
    T[Typed command] --> R[Rule router]
    R --> A[Validated action]
    A --> P[Step-by-step plan]
    P --> D[Dry run: print the plan]
    P --> G[Safety checks]
    G --> W[Windows backend]
    K[Push-to-talk key] --> M[Microphone] --> F[WAV file]
    F -. "T07, not merged" .-> S[Moonshine speech-to-text]
    S -.-> R
```

| File | Job |
|---|---|
| `src/ultron/router.py` | Matches text to a known command. Commands like "don't close the tab" do nothing |
| `src/ultron/actions.py` | Allows six action types and rejects unknown fields, control characters and oversized input |
| `src/ultron/executor.py` | Builds the plan, runs the safety checks and handles dry run, timeouts and cancelling |
| `src/ultron/win_backend.py` | The only file that launches apps, sends keys or opens URLs |
| `src/ultron/audio.py`, `hotkeys.py` | Push-to-talk recording |
| `src/ultron/config.py` | Loads `config.toml` and rejects missing, unknown or wrong-type settings |
| `src/ultron/telemetry.py` | Latency timing. Built and tested, but not connected to the commands yet |

## Setup

You need Windows 11, Git and Python 3.11. In PowerShell:

```powershell
git clone -b main https://github.com/HeetHappysoul/ULTRON.git
cd ULTRON
py -3.11 -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
```

Check that it works:

```powershell
.venv\Scripts\python -m ruff check .
.venv\Scripts\python -m pytest
.venv\Scripts\python -m ultron.executor "open notepad"
```

The last command is a dry run, so it only prints the plan.

These two commands do touch your PC:

```powershell
# Runs the action after a 5-second countdown. Ctrl+C during the countdown aborts it.
.venv\Scripts\python -m ultron.executor --live "open notepad"

# Records one clip while you hold Right Ctrl. Esc cancels.
.venv\Scripts\python -m ultron.audio --record
```

Commands it knows: open, launch or start Chrome, Brave, Notepad, Calculator, File Explorer or VS Code; `new tab`; `close tab`; `type <text>`; `search youtube for <query>`; `play <query> on youtube`.

## Key decisions

The full list is in [docs/DECISIONS.md](docs/DECISIONS.md).

| Decision | Why | Trade-off |
|---|---|---|
| Fixed rules instead of an AI model for routing | The same words always give the same action | Only understands phrases it has rules for |
| Check the browser by process name, not window title | A file called "Brave new world.txt" could fool a title check | New browsers must be added to `config.toml` |
| Block typing into terminals | Typed text could run as a command | You can't dictate into a terminal |
| Type in 16-character chunks | Long typing can be cancelled partway | Up to 16 characters may still appear |
| Keyboard callbacks only add to a queue | Slow work in a Windows keyboard hook can drop key presses | Needs a separate worker thread |
| Load Windows libraries only when needed | Tests also run on Linux in CI | Import problems show up later, at run time |

## Test results

Run on 25 December 2026 on Windows 11 with Python 3.11:

- `pytest`: 216 passed
- `ruff check .`: all checks passed

CI runs the same checks on Windows and Ubuntu. The tests use fake keyboards, microphones and windows, so they show the logic is right, not that every real app behaves. There is no measured speech accuracy or speed result yet.

## What works and what doesn't

**Works on this branch**
- Typed commands, with dry run as the default and `--live` as an opt-in
- Push-to-talk recording to a WAV file

**In progress**
- T07: offline speech-to-text with Moonshine, on the branch `task/T07-stt`. It is waiting for a live microphone test. Even there, spoken commands only produce a dry run.

**Known limits**
- Windows only for real actions
- English phrases only, matched against a fixed list
- YouTube commands open a website, so they need the internet

## How I use AI on this project

AI tools write much of this code, under rules I enforce. [AGENTS.md](AGENTS.md) is the rulebook:

- **Gemini** builds one small task at a time on its own branch.
- **Claude** reviews the work. It also drafted this README.
- **I** choose the tasks, run the live tests on my PC and decide what gets merged.

Tests and lint must pass before a task is pushed, and decisions are written down in `docs/`.

## Licence

[MIT](LICENSE)
