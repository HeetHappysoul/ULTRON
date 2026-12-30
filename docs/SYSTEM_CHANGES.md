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
- **Touches:** `.venv\` directory inside `C:\path\to\Ultron` (gitignored).
- **Risk:** low
- **Result:** Created `.venv` with Python 3.11.9; `sys.prefix` verified as `C:\path\to\Ultron\.venv`.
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
- **Result:** Installed `ultron==0.0.1` in editable mode pointing to `C:\path\to\Ultron` inside `.venv`.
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

## 2026-12-14 11:03 | T06 | Install numpy==2.4.6 in .venv
- **Why:** Approved dependency for audio sample buffers and WAV serialization (latest stable supporting Python 3.11).
- **Command:** `.venv\Scripts\python -m pip install --no-input numpy==2.4.6`
- **Touches:** `.venv\` packages only.
- **Risk:** low
- **Result:** Installed `numpy-2.4.6` in `.venv`.
- **Undo:** `.venv\Scripts\python -m pip uninstall -y numpy` (via `pip uninstall numpy`)

## 2026-12-14 11:03 | T06 | Install sounddevice==0.5.6 in .venv
- **Why:** Approved Windows-only dependency for `MicSource` (`sounddevice.InputStream`).
- **Command:** `.venv\Scripts\python -m pip install --no-input sounddevice==0.5.6`
- **Touches:** `.venv\` packages only (plus bundled PortAudio DLL inside `.venv`).
- **Risk:** low
- **Result:** Installed `sounddevice-0.5.6` (with transitive dependencies `cffi-2.1.1`, `pycparser-3.12`) in `.venv`.
- **Undo:** `.venv\Scripts\python -m pip uninstall -y sounddevice` (via `pip uninstall sounddevice`)

## 2026-12-14 11:03 | T06 | Keyboard hook (pynput Listener) and microphone access (sounddevice InputStream)
- **Why:** Push-to-talk recording CLI (`--record`) monitors global `ptt_key`/`Esc` key events (non-suppressing) and captures mono 16 kHz microphone input with a 30 s overall timeout and 15 s max recording duration.
- **Command:** `.venv\Scripts\python -m ultron.audio --record`
- **Touches:** Global keyboard hook (read-only listener, Esc kill switch, 30 s timeout) and default microphone input device, writing `recordings/test.wav` (gitignored).
- **Risk:** med
- **Result:** Not run by agent; human-only live test (see Human live test checklist).
- **Undo:** Press `Esc` or `Ctrl+C` (or wait for 30 s timeout); delete `recordings/test.wav` if present.

## 2026-12-14 11:31 | T07 | Install moonshine-voice==0.1.6 into rebuilt .venv (run by human)
- **Why:** Approved CPU STT dependency (`moonshine-voice`), run in user's own PowerShell; human rebuilt `.venv` from scratch (removing `faster-whisper` and its dependencies) and installed `moonshine-voice==0.1.6`.
- **Command:** `.venv\Scripts\python -m pip install --no-input moonshine-voice==0.1.6`
- **Touches:** `.venv\` packages only.
- **Risk:** low
- **Result:** run by human — `.venv` rebuilt cleanly and `moonshine-voice==0.1.6` installed (alongside pinned project deps; `faster-whisper` removed).
- **Undo:** `.venv\Scripts\python -m pip uninstall -y moonshine-voice`

## 2026-12-14 11:31 | T07 | Download Moonshine Small Streaming English model into models/ (run by human)
- **Why:** Cache the English `small_streaming` model locally inside `models/` (`MOONSHINE_VOICE_CACHE`) for offline CPU transcription.
- **Command:** `$env:MOONSHINE_VOICE_CACHE = "C:\path\to\Ultron\models"; .venv\Scripts\python -m moonshine_voice.download --language en --model-arch 4`
- **Touches:** `models\` directory inside `C:\path\to\Ultron` (gitignored).
- **Risk:** low
- **Result:** run by human — 10 files (144,131,404 bytes / ~137.45 MiB) cached in `models\`.
- **Undo:** Delete downloaded model directory inside `models\` (only after `YES DELETE` approval).

## 2026-12-15 15:52 | T07 | Turn off Windows Smart App Control (run by human)
- **Why:** Allow native `.ort`/DLL runtime loading in `.venv` for `moonshine-voice` on Windows.
- **Command:** Windows Security setting changed by human.
- **Touches:** Windows system security setting (outside repository).
- **Risk:** med
- **Result:** run by human — Smart App Control turned off.
- **Undo:** Re-enable Smart App Control in Windows Security settings (note: Windows requires reset/clean install if permanently disabled).

## 2026-12-25 12:31 | docs | Test README setup in a throwaway clone
- **Why:** Prove the README setup steps work from a clean clone.
- **Command:** `py -3.11 -m venv .venv` then `.venv\Scripts\python -m pip install -e ".[dev]"`
- **Touches:** `.venv\` inside a separate throwaway clone only.
- **Risk:** low
- **Result:** see `docs/PROGRESS.md` entry for 2026-12-25.
- **Undo:** Delete the throwaway clone.

## 2026-12-26 09:35 | T08 | Copy the speech model into this clone
- **Why:** The voice tests need the real Moonshine model. It was already on this PC, so nothing was downloaded.
- **Command:** `cp -r ../../Ultron/models/. models/`
- **Touches:** `models\` in this clone only (gitignored, 138 MB). The old folder was only read.
- **Risk:** low
- **Result:** Copied. The model loads and transcribes with networking blocked.
- **Undo:** Delete `models\` (only after `YES DELETE`).

## 2026-12-26 09:40 | T08 | Assistant session: keyboard hook, microphone, simulated input
- **Why:** `python -m ultron` listens for the talk key and records while it is held. `--hands-free` keeps the microphone open. `--live` sends keys, opens apps and closes windows.
- **Command:** `.venv\Scripts\python -m ultron [--live] [--hands-free]`
- **Touches:** Read-only keyboard hook, default microphone, default speaker, and with `--live` the desktop. Writes timings (never words) to `logs\latency.jsonl`.
- **Kill switch:** Esc stops the current action or speech. Ctrl+C quits. The session ends by itself after `idle_timeout_min`.
- **Risk:** med
- **Result:** Not run by the agent with a microphone, speaker or `--live`. Human-only live test.
- **Undo:** Ctrl+C. Delete `logs\` if not wanted.

## 2026-12-26 10:40 | T09 | Close small test windows through real Windows messages
- **Why:** Check that closing by name reaches only the right app.
- **Command:** A temporary script opened three 50x50 windows off-screen, without taking focus, and closed them by name.
- **Touches:** Only windows created by the script. The open windows of other apps were listed (read-only) but not changed.
- **Risk:** low
- **Result:** Two windows of one app closed, the other app stayed open, and a window that refused to close was reported.
- **Undo:** Not needed. The script ended its own windows.

## 2026-12-26 11:05 | T10 | Create .venv in this clone and install uiautomation==2.0.29
- **Why:** Find text boxes by name. The package was approved by the human for step 2. This clone had no `.venv` yet.
- **Command:** `py -3.11 -m venv .venv`, then `.venv\Scripts\python -m pip install --no-input -e ".[dev]"`
- **Touches:** `.venv\` in this clone only (gitignored). Installs the packages already pinned in `pyproject.toml`, plus `uiautomation` and its dependency `comtypes`.
- **Risk:** low
- **Result:** Installed `uiautomation-2.0.29` and `comtypes-1.5.1` with the packages already pinned.
- **Undo:** `.venv\Scripts\python -m pip uninstall -y uiautomation comtypes`

## 2026-12-26 11:30 | T10 | Check text boxes with an off-screen test window
- **Why:** Confirm that real Windows text boxes are found, named and read correctly.
- **Command:** A temporary script opened one off-screen window that never took focus. It also listed the names of text boxes in open windows (read-only).
- **Touches:** Text was changed only in the script's own window. No keys were pressed.
- **Risk:** low
- **Result:** Password box recognised, read-only box ignored, new text confirmed.
- **Undo:** Not needed. The script ended its own window.

## 2026-12-26 12:30 | T11 | Download EmbeddingGemma 300M (q4) into models/
- **Why:** Test whether comparing meanings catches wordings that the fixed phrases miss. Approved by the human.
- **Command:** `get_embedding_model("embeddinggemma-300m", "q4", cache_root="models")` from the installed `moonshine-voice`
- **Touches:** `models\` in this clone only (gitignored). About 200 MB from `download.moonshine.ai`.
- **Risk:** low
- **Result:** Downloaded `model_q4.ort` (197,683,216 bytes) and `tokenizer.bin` (2,578,500 bytes).
- **Undo:** Delete `models\download.moonshine.ai\model\embeddinggemma-300m` (only after `YES DELETE`).

## 2026-12-26 11:05 | T11 | Correction: wrong times in earlier entries
- **Why:** Some times written on 2026-12-26 were estimates and later than the real clock.
- **Correct times:** T09 test windows: before 10:09. T10 `.venv`: 10:11. T10 test window: before 10:21. T11 model download: 10:41. (From file and commit times.)
- **Risk:** none

## 2026-12-26 13:13 | T16 | Live checks by the agent on real apps
- **Why:** The human asked the agent to check Ultron itself during a break.
- **Command:** A temporary script that feeds recordings and text to Ultron in live mode.
- **Touches:** Opens and closes Calculator, Character Map and Clock. Opens one browser window with its own temporary profile and types into it. Windows that were already open are not closed or typed into.
- **Kill switch:** Before each action that types, the script checks that its own window is in front, and stops if not. No microphone and no speaker.
- **Risk:** med (approved by the human's request)
- **Result:** Everything opened was closed, and the temporary profiles were deleted. Caps Lock was already on and was left on.
- **Undo:** The script closes what it opened and deletes its temporary profile.

## 2026-12-26 15:25 | T17-T19 | Live checks by the agent (logged late, after they ran)
- **Why:** Check switching between apps, and that the on-screen bar never takes focus.
- **Command:** Temporary scripts, no microphone and no speaker.
- **Touches:** T17: opened, switched between and closed Character Map and Calculator. T19: opened and closed the bar many times, and typed two recorded sentences into a browser page with its own temporary profile. Focus was given back afterwards.
- **Kill switch:** Before typing, the script stops unless its own window is in front.
- **Risk:** med
- **Result:** Everything opened was closed, and the temporary profile was deleted. One early screenshot attempt captured part of the user's screen, because the bar was hidden behind other windows. Those pictures were deleted at once and never committed. Later pictures show only the bar's own window.
- **Undo:** Not needed.

## 2026-12-26 15:29 | T20 | Typing tests in real Notepad
- **Why:** The human's live test typed "ello ddddd" instead of "hello world".
- **Command:** A temporary script opens its own temporary text file in Notepad, types into it, saves it and closes only that tab.
- **Touches:** Notepad, one temporary file. Other tabs and windows are not typed into or closed.
- **Kill switch:** Before every action the script checks that its own file name is in the title of the window in front, and stops if not.
- **Risk:** med (the human asked the agent to test it)
- **Result:** see docs/PROGRESS.md, T20.
- **Undo:** The temporary file is deleted.

## 2026-12-26 15:40 | T20 | Bar, screen edge and typing together
- **Why:** Prove the new bar and screen edge never take focus and never disturb typing.
- **Command:** A temporary script shows the bar and edge, opens its own temporary text file in Notepad and gives the real assistant "type ..." commands. It also looks, without clicking, for a save question in open Notepad windows.
- **Touches:** Notepad, one temporary file. Other tabs and windows are not typed into or closed.
- **Kill switch:** Every command is refused unless the script's own file name is in the title of the window in front.
- **Risk:** med (the human asked the agent to test it)
- **Result:** see docs/PROGRESS.md, T20.
- **Undo:** The temporary file is deleted.

## 2026-12-26 15:51 | T20 | Mute the PC's sound while talking
- **Why:** The human asked for it: music and videos should not reach the microphone.
- **Command:** `python -m ultron --live` now mutes the default speaker while the talk key is held. Tested by the agent with short mutes of under a second each.
- **Touches:** The Windows mute switch. The volume level is never changed.
- **Kill switch:** The sound comes back when the key is let go, on Esc, after 15 seconds, on a microphone error, on Ctrl+C and when the terminal is closed.
- **Risk:** low
- **Result:** see docs/PROGRESS.md, T20.
- **Undo:** `mute_while_talking = false` in `config.toml`. If Ultron is force-killed while the key is held, press the mute key.

## 2026-12-26 15:52 | T20 | Black bar and dark screen edge while typing
- **Why:** Repeat the focus and typing check with the new look.
- **Command / Touches / Kill switch / Undo:** The same as "Bar, screen edge and typing together" above, with a new temporary file.
- **Risk:** med (the human asked the agent to test it)
- **Result:** see docs/PROGRESS.md, T20.

## 2026-12-26 | T21 | Clicking things by name in real windows
- **Why:** Prove that "click ..." finds and clicks the right thing, and never clicks Delete.
- **Command:** Temporary scripts give the real assistant commands as text. They move the mouse and click.
- **Touches:** A test page in Edge with its own temporary profile, Calculator, and File Explorer on a new temporary folder. No other window is clicked.
- **Kill switch:** Every click and key press is refused unless the script's own window is in front. A real Esc stops it.
- **Risk:** med (the human asked the agent to test it)
- **Result:** see docs/PROGRESS.md, T21.
- **Undo:** The scripts close the windows they opened and delete their temporary files.

## 2026-12-26 | T21 | Stress tests for speed
- **Why:** The human asked for heavy testing, to find and fix what is slow.
- **Command:** Temporary scripts give the real assistant commands on heavy pages, a page that keeps changing, a folder with 3,000 empty files, and a small window that is frozen on purpose.
- **Touches:** Edge with its own temporary profile, File Explorer on a temporary folder, small test windows. Some runs keep up to 6 of the 16 processor threads busy for under a minute. No other window is clicked, and the microphone is not used.
- **Kill switch:** Every click and key press is refused unless the script's own window is in front. A real Esc stops it.
- **Risk:** med (the human asked for it)
- **Result:** see docs/PROGRESS.md, T21.
- **Undo:** The scripts close what they opened and delete their temporary files.

## 2026-12-27 10:50 | T22 | Typing and closing tests in new Notepad windows
- **Why:** In a live test, "open Notepad and write hello world" was not confirmed, and Notepad's save question was not noticed. Both must be reproduced.
- **Command:** Temporary scripts open a new, empty Notepad window, type sample text into it, ask only that window to close, and answer its save question.
- **Touches:** Only Notepad windows that did not exist before the script started and are empty. The human's own Notepad window and tabs are not typed into, clicked or closed. Tabs are counted before and after.
- **Kill switch:** Every click and key press is refused unless the script's own window is in front. A real Esc stops it. Each script ends within a minute.
- **Risk:** med (the human asked for fixes from this log)
- **Result:** see docs/PROGRESS.md, T22.
- **Undo:** The scripts close the windows they opened.

## 2026-12-30 | T23 | Safety checks in test windows
- **Why:** A review found that Ultron types and presses Enter in terminals it does not know, and clicks risky buttons without asking. This must be confirmed on a real PC before it is fixed.
- **Command:** Temporary scripts open VS Code (temporary profile and folder), Git Bash without start-up files, PowerShell ISE, a classic console with Python, the Run box, and a test page in Edge (temporary profile). They say "type hello", "press enter" and "click ..." to the real assistant.
- **Touches:** Only those windows. The only text typed is "hello", which is not a command on this PC. The buttons on the test page only change the page's title. No real delete, reset or payment.
- **Kill switch:** Every click and key press is refused unless the script's own window is in front. A real Esc stops it. Each script ends within about a minute.
- **Risk:** med (the human asked for it)
- **Result:** see docs/PROGRESS.md, T23.
- **Undo:** The scripts close the windows they opened and delete their temporary files.
