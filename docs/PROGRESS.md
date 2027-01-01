# Progress Log

## 2026-12-13 | T00 — Repo skeleton
- Switched to branch `task/T00-repo-skeleton`.
- Created `AGENTS.md` (with Rule 7 Python Isolation), `docs/HANDOFF.md`, `docs/PROGRESS.md`, `docs/DECISIONS.md`, and `docs/SYSTEM_CHANGES.md`.
- Added `pyproject.toml` (`ultron` package, `src` layout, Python `>=3.11`, dev deps `pytest==9.2.0` and `ruff==0.17.7` only), `src/ultron/__init__.py` (`__version__ = "0.0.1"`), `tests/test_smoke.py`, `.gitignore`, `README.md` (`Status: T00`), and `.github/workflows/ci.yml`.
- Created local `.venv` via `py -3.11 -m venv .venv` after Python 3.11 was installed by the user, verified `sys.prefix`, and installed `pytest==9.2.0` and `ruff==0.17.7`.
- Verified `.venv\Scripts\python -m ruff check .` and `.venv\Scripts\python -m pytest` both pass locally.

## 2026-12-13 | T01 — Config loader + latency telemetry
- Executed `APPROVED T00`: merged `task/T00-repo-skeleton` into `main` and pushed `origin/main` (`2b56e25`).
- Created branch `task/T01-config-telemetry` from `main`.
- Updated `AGENTS.md` with the fewer-round-trips loop update and Rule 8 (non-interactive installer flags).
- Updated `README.md` (`Status: T01`) and added `config.toml`, `src/ultron/config.py`, `src/ultron/telemetry.py`, `tests/test_config.py`, and `tests/test_telemetry.py` using Python 3.11 standard library only.
- Verified `.venv\Scripts\python -m ruff check .` and `.venv\Scripts\python -m pytest` pass locally with all tests isolated to `tmp_path`.
- Updated `AGENTS.md` with auto-push task branch rule, re-ran `ruff` + `pytest`, and pushed `task/T01-config-telemetry` for review.

## 2026-12-13 | T02 — Action format (the "order form")
- Executed `APPROVED T01`: merged `task/T01-config-telemetry` into `main` (`989824b`) and pushed `origin/main`.
- Created branch `task/T02-actions` from `main`.
- Implemented `ActionType`, `Action`, `ActionError`, `parse_action`, and `safe_parse` in `src/ultron/actions.py` using stdlib only.
- Added comprehensive validation and fallback tests in `tests/test_actions.py`, and updated `README.md` to `Status: T02`.
- Fixed `CHANGES T02`: rejected `str` payloads > 4096 chars before `json.loads` and converted `RecursionError` to `ActionError` in `src/ultron/actions.py`, with matching tests in `tests/test_actions.py`.

## 2026-12-13 | T03 — Rule router (typed text -> action)
- Executed `APPROVED T02`: merged `task/T02-actions` into `main` (`8554f50`) and pushed `origin/main`.
- Created branch `task/T03-rule-router` from `main`.
- Installed `ultron==0.0.1` in editable mode inside `.venv` (`.venv\Scripts\python -m pip install -e .`, logged in `docs/SYSTEM_CHANGES.md`).
- Implemented `normalize()`, `DEFAULT_RULES`, `RouteResult`, `RuleRouter`, and CLI `python -m ultron.router` in `src/ultron/router.py`.
- Added parametrized matching, non-matching, negation, validation, performance, and CLI tests in `tests/test_router.py`; updated `README.md` to `Status: T03`.

## 2026-12-13 | T04 — Executor core (plan + dry run)
- Created branch `task/T04-executor-core` from updated `main` (`f19d0c7`).
- Extended `config.toml` and `src/ultron/config.py` with `[executor]` and `[apps]` allowlist validation (`ExecutorConfig`, `AppEntry`), and updated `tests/test_config.py`.
- Implemented step dataclasses, `ExecError`, `plan()`, `OSBackend` protocol, `ExecResult`, `Executor`, and dry-run CLI (`python -m ultron.executor`) in `src/ultron/executor.py`.
- Added `FakeBackend` in `tests/fakes.py` and full executor/planning/polling/guard tests in `tests/test_executor.py`; updated `README.md` to `Status: T04`.

## 2026-12-13 | T05 — Windows backend + live CLI
- Created branch `task/T05-windows-backend` from updated `main` (`c2d1b8b`).
- Added Windows-only dependencies `pywin32==312` and `pynput==1.8.2` (`; sys_platform == "win32"`) to `pyproject.toml`, installed into `.venv`, and logged in `docs/SYSTEM_CHANGES.md`.
- Updated `config.toml`, `src/ultron/config.py`, and `tests/test_config.py` to replace `browser_titles` with `browser_processes`.
- Implemented `WindowsBackend` in `src/ultron/win_backend.py` with lazy Windows imports (`__init__`-only), `os.startfile`, `pynput.keyboard.Controller`, `webbrowser.open`, `foreground_title()`, and `foreground_process()`.
- Updated `src/ultron/executor.py` with `foreground_process()` on `OSBackend`, process-based `RequireBrowser`, 16-char chunked typing with cancel checks, and `--live` CLI (with 5s countdown, non-Windows refusal).
- Updated `tests/fakes.py` and `tests/test_executor.py`, added `tests/test_win_backend.py`, and updated `README.md` (`Status: T05`).
- Addressed `CHANGES T05`: added `[executor].no_type_processes` terminal typing guard to `config.toml`, `config.py`, `executor.py`, and tests; updated both YouTube templates in `router.py` to extract original-case/punctuation queries with normalized fallback and tests.

## 2026-12-14 | T06 — Push-to-talk recording
- Created branch `task/T06-push-to-talk` from updated `main` (`02510b7`).
- Added `brave` to `config.toml` `[apps]` and `open/launch/start brave` to `src/ultron/router.py`, plus `[audio]` config and validation in `src/ultron/config.py`, and `recordings/` to `.gitignore`.
- Installed `numpy==2.4.6` and `sounddevice==0.5.6` (`; sys_platform == "win32"`) into `.venv` and recorded them in `pyproject.toml` and `docs/SYSTEM_CHANGES.md` (along with the medium-risk human-only keyboard-hook/mic entry).
- Implemented `AudioSource`, lazy `MicSource`, `PushToTalk` (`IDLE -> RECORDING -> IDLE`, min/max duration, Esc discard, async Windows `winsound.Beep`), `save_wav()`, and `python -m ultron.audio --record` CLI in `src/ultron/audio.py`.
- Implemented non-suppressing `HotkeyListener` with key-repeat filtering and Esc cancel in `src/ultron/hotkeys.py`, plus unit tests in `tests/test_audio.py`, `tests/test_hotkeys.py`, and updated `tests/test_config.py`, `tests/test_router.py`, `tests/test_executor.py`, and `README.md` (`Status: T06`).
- Addressed `CHANGES T06`: cleared `cancel_event` in `PushToTalk.press()`, decoupled `HotkeyListener` to enqueue `"press"`/`"release"`/`"cancel"` onto `queue.Queue`, added `PTTWorker` thread in `src/ultron/audio.py` (ignoring idle Esc in `--record`), and updated `tests/test_hotkeys.py` + `tests/test_audio.py`.

## 2026-12-14 | T07 — Speech-to-text with Moonshine (CPU) (WIP before human install/download)
- Created branch `task/T07-stt` from local `main` (`b9a7bb6`).
- Implemented T06 extras: start beep plays before `MicSource.start()` in `src/ultron/audio.py`, `--record` prints `rms` and `clipped_pct`, and all CLIs (`router`, `executor`, `audio`, `stt`) catch `KeyboardInterrupt` cleanly (`"Stopped."`).
- Added `[stt]` config (`engine`, `language`, `model_arch`, `models_dir`) in `config.toml` and `src/ultron/config.py`.
- Implemented `STTEngine`, `TranscriptResult`, `STTError`, `MoonshineSTT`, and `--file` / `--listen` CLIs in `src/ultron/stt.py` plus fake-engine tests in `tests/test_stt.py` and updated `tests/test_config.py`, `tests/test_executor.py`, `tests/test_audio.py`, `tests/test_router.py`, and `README.md` (`Status: T07`).
- Logged human-run `moonshine-voice` install and model download in `docs/SYSTEM_CHANGES.md` and recorded Moonshine vs Whisper choice in `docs/DECISIONS.md`.
- Human rebuilt `.venv`, installed `moonshine-voice==0.1.6`, turned off Smart App Control, and downloaded the Small Streaming English model (`10` files, `144,131,404` bytes) into `models/`.
- Verified `moonshine_voice==0.1.6` API (`ModelArch.SMALL_STREAMING`, `get_model_for_language`, `Transcriber`, `transcribe_without_streaming`), pinned `moonshine-voice==0.1.6` in `pyproject.toml`, updated `docs/SYSTEM_CHANGES.md`, ran `--file` on `recordings/test.wav` (`stt_ms=66.43`, `text=""`) and `beckett.wav` (`stt_ms=713.43`), and measured load/transcribe CPU & RAM.

## 2026-12-25 | docs — README and licence
- Created branch `task/docs-readme-licence` from `main` (`b9a7bb6`). No code changed.
- Rewrote `README.md` (what works, limits, setup, decisions, AI workflow) and added an MIT `LICENSE`.
- Followed the README setup steps in a clean clone on Windows 11 with Python 3.11: `ruff check .` passed, `pytest` gave 216 passed, and the dry-run commands printed the output shown in the README. `--live` and `--record` were not run.
- Not merged: waiting for the human's approval, as `AGENTS.md` requires.

## 2026-12-26 | T08 — Voice assistant
- Created branch `task/T08-voice-assistant` from `main` (`bdbd715`) and merged `task/T07-stt` into it. `main` was not changed.
- Added 15 actions (`actions.py`), a `[sites]` and an `[assistant]` config section, and matching executor steps and Windows backend calls.
- Added `understand.py` (everyday wording, near matches, joined commands, yes/no), `durations.py`, `timers.py`, `speech.py`, `wake.py`, `assistant.py`, `app.py` and `python -m ultron`.
- Fixed: a microphone error used to end the recording thread silently, and one shared cancel flag could lose an Esc press.
- Added `evaluation/` with synthetic-voice tests. Blind set 1: 47/90 clean on frozen code `565acb8` (51 with the later scoring). Blind set 2: 59/90 clean on tag `voice-freeze-2`. Ordinary talk acted on: 0/60 both times.
- `ruff check .` clean and `pytest` 416 passed on Windows 11, Python 3.11.
- No new packages and no downloads. Microphone, speaker and `--live` were not run by the agent.

## 2026-12-26 | T09 — Open and close apps by name
- Created branch `task/T09-apps-by-name` from `task/T08-voice-assistant`, which is not merged yet.
- Added `apps.py` (Start menu list, spoken names, window ownership), the `close_app` action, and matching executor steps and Windows backend calls.
- Fixed: "close the door" and "open the window a little" no longer offer to close a window. COM is now set up in the main thread even if the voice thread starts first.
- `ruff check .` clean and `pytest` 464 passed. All earlier voice scores unchanged with 103 installed apps loaded.
- No new packages and no downloads. Opening a real app was not run by the agent.

## 2026-12-26 | T10 — Type into a named text box
- Created branch `task/T10-type-into-box` from `task/T09-apps-by-name`. T08, T09 and T10 are not merged.
- Added `boxes.py`, the `type_in_box` action, and matching executor steps and Windows backend calls.
- Added `uiautomation==2.0.29` (approved) and created `.venv` in this clone.
- Fixed while testing: "... in the search box please" typed the whole sentence, and a misheard "write" could offer to press Enter alone.
- `ruff check .` clean and `pytest` 505 passed. All earlier voice scores unchanged.
- Typing into a real app was not run by the agent.

## 2026-12-26 | T11 — Match new wordings by meaning
- Created branch `task/T11-meaning-match` from `task/T10-type-into-box`. T08 to T11 are not merged.
- Added `meaning.py`, the `match_meaning` setting and `python -m ultron --get-model`. Ultron works without the model too.
- Blind set 3 (75 sentences by a separate agent) was run once on tag `voice-freeze-3`, with and without the model: 79 and 67 of 100 commands understood in clean audio, 71 and 61 in noise. Reactions to ordinary talk: 0.
- Fixed after that test: "hide everything and show me the desktop" ran twice, half-answered questions, commands followed by a reason, "mute, no", and "write down ...".
- `ruff check .` clean and `pytest` 534 passed.
- Not run by the agent: microphone, speaker and `--live`.

## 2026-12-26 | T12 — Fixes from the first live test
- Created branch `task/T12-live-fixes` from `task/T11-meaning-match`.
- Live, by the human: "what time is it" and "open Notepad" were heard and answered in practice mode (about 0.1 s). In live mode, "open Paint" was misheard three times. The talk key was shared with another voice app.
- Changed: talk key F8, beep after the microphone is ready, stray "you" removed, more in the timing log.
- Tried and removed: hints for all installed app names. They made older voice scores worse.
- `ruff check .` clean and `pytest` 542 passed.

## 2026-12-26 | T13 — Indian English and lost answers
- Created branch `task/T13-indian-english` from `task/T12-live-fixes`.
- Live, by the human: opening Calculator worked. "Close the calculator" was understood, but the spoken "yes" was misheard. "Paint" was heard as "page" and "Bain".
- Added `sounds.py`, repeated questions, more ways to say yes, false-start handling and a microphone that is set up once.
- Added `evaluation/record_my_voice.py` and `evaluation/my_voice_eval.py`.
- `ruff check .` clean and `pytest` 578 passed. Rechecked voice sets did not get worse.

## 2026-12-26 | T14 — The missing pause
- Created branch `task/T14-end-pause` from `task/T13-indian-english`.
- The human recorded 30 lines. Today's model understood 19, and 29 with silence added at the end. The microphone was ready in about 0.06 s, down from about 0.5 s.
- `evaluation/voice_eval.py` now ends clips the way a talk key does.
- `ruff check .` clean and `pytest` 579 passed.

## 2026-12-26 | T15 — Search here, and apps that open behind
- Created branch `task/T15-search-here` from `task/T14-end-pause`.
- Live, by the human (check 3 passed): opened and closed Paint and Calculator, answered "yes" by voice, opened Brave and YouTube. The microphone was ready in about 0.05 s.
- Fixed two flaws from that session: search ignored the open site, and Paint opened behind other windows.
- `ruff check .` clean and `pytest` 593 passed. Neither fix has been tried live yet.

## 2026-12-26 | T16 — Second listen, and checks on real windows
- Created branch `task/T16-second-listen` from `task/T15-search-here`.
- Live, by the human: "search" without "for" was not understood, Paint opened behind, and "Paint" was once heard as "page". All three are handled now.
- Live, by the agent, with recordings and text (no microphone): opened and closed Calculator, Character Map and Clock, in front 10 of 10 times. Typed into boxes and searched YouTube in a browser window with a temporary profile. Everything opened was closed again.
- That run found four faults that simulated tests had missed: capitals with Caps Lock on, the wrong box on a new page, a second search added to the first, and giving up too early on slow pages. All fixed and repeated.
- Blind set 4, once on frozen code (tag `voice-freeze-4`): 88 of 100 understood in clean audio and 83 in noise.
- `ruff check .` clean and `pytest` 615 passed.

## 2026-12-26 | T17 — Switch to an open app
- Created branch `task/T17-switch-to` from `task/T16-second-listen`.
- Live, by the human, by voice: Paint opened in front, YouTube opened, and "search ..." ran on YouTube.
- Fixed from that session: "switch back to Claude", "search ... in search bar and enter", and a false-start rule that dropped the first "search". "Claude" was added to `your_words`.
- Live, by the agent: switched between two real apps 12 times out of 12, about 0.1 s each, with no second copy opened.
- `ruff check .` clean and `pytest` 627 passed.

## 2026-12-26 | T18 — Hearing its name
- Created branch `task/T18-wake-word` from `task/T17-switch-to`.
- Live, by the human: unsaved Notepad text came back after closing by voice (check 4 passed). Hands-free answered two commands, but missed the name about half the time, mostly after other speech.
- Built `evaluation/my_wake_eval.py` from the human's recordings and found three causes: the name was only accepted at the start, it was often misheard, and long talk was treated as noise.
- Result on the same 100 cases: 15 before, 92 after. Harder version: 206 of 240. No false wake-ups in 221 sentences, or in 89 seconds of other people's speech.
- `python evaluation/record_my_voice.py --wake` records 10 new lines for a fair test.
- `ruff check .` clean and `pytest` 647 passed.
- Later the same day, 10 new recordings, scored once on unchanged code: 8 of 8 calls caught, 2 of 2 other lines ignored. Line 5 was read as line 6 by mistake, and Ultron did what was said. The human also tried hands-free live, and "Ultron, open Calculator" was caught.

## 2026-12-26 | T18 merged, T19 — On-screen bar
- T08 to T18 were merged into `main` (`059d81c`) after `APPROVED T18`. Pressing Esc was checked live by the human first.
- Created branch `task/T19-voice-bar` from `main`.
- Added `bar.py`, the `show_bar` setting and `--no-bar`. It shows listening with a moving sound level, thinking, replies, questions, timers and problems.
- Checked by the agent on real windows, with the human's recordings: two sentences were typed into a browser page while the bar was showing, and the bar never had focus. The page used a temporary profile, now deleted.
- `ruff check .` clean and `pytest` 661 passed. No new packages.
- Needs hardware check: how it feels with a real microphone.

## 2026-12-26 | T20 — Typing fixed, new bar, glowing screen edge
- Created branch `task/T20-glow-bar` from `task/T19-voice-bar`.
- The human's live try of T19 failed: "Hello World" arrived in Notepad as "ello ddddd", and some speech was missed.
- Typing: the fault was reproduced in real Notepad (0 of 6 exact) and fixed. After the fix: 5 of 6, 6 of 6 with a busy PC, then 16 of 16 with long text. The one miss was cut short at "jumps". It did not come back in the later runs and its cause is not known. Ultron now reads text back and says so if it is wrong.
- Missed speech: the first 0.13 seconds of every recording were thrown away. Fixed. "Open Notepad and right hello" now means "write hello".
- New bar and screen edge, tested together with the real assistant in Notepad: 12 of 12 texts exact, the edge lit 12 of 12 times, and the bar never had focus.
- After the change: the human's 30 recordings 30 of 30, blind set 4 had 90 clean and 85 noisy of 100 done or asked first, and 0 of 50 ordinary sentences were acted on.
- Not explained: closing Notepad with two windows failed once for the human. No save question was open when checked later. If an app stays open, its window now comes to the front.
- `ruff check .` clean and `pytest` 678 passed. No new packages.
- Needs hardware check: a real microphone, and how the bar and edge look on screen.

## 2026-12-26 | T20 — Changes after the human's review
- The human did not like the coloured bar and edge, and asked for minimal black and for muting while talking.
- Bar and screen edge redrawn in black and white. Checked again in real Notepad: 6 of 6 texts exact, never had focus, and 0 of 10 fresh programs took focus.
- Muting checked on the real speaker: muted 0.1 to 0.3 seconds after the key press, and back after letting go, Ctrl+C and closing the window. The first Ctrl+C and close checks were not valid because the test itself was wrong. They were repeated.
- Other endings (Esc, too short, too long, microphone error) are covered by tests with a fake speaker.
- `ruff check .` clean and `pytest` 684 passed. No new packages.
- Needs hardware check: a real microphone with music playing, and how it looks on screen.

## 2026-12-26 | T21 — Clicking things by name
- Created branch `task/T21-click-by-name` from `task/T20-glow-bar`.
- New: click, double click and right click by name, "the second link", number tags, back, forward, refresh, next and previous tab, reopen tab, zoom, scroll to top or bottom, snap left or right, and pressing Escape, Tab, space or arrows.
- Real browser, own test page: first run 22 of 25. It clicked a notice covering a button, could not click an option in a drop-down list, and lost the window after snapping. All fixed: 26 of 26, median 0.12 seconds.
- Calculator and File Explorer: first run 6 of 7, because "my folder" was read as "folder". Fixed: 7 of 7. Delete was in the menu and was not clicked.
- A test was skipping itself and hid that the bar no longer opened. The bar is fixed, and the test now fails on a code error instead of skipping.
- Speech: blind set 4 is unchanged (72 and 67 of 100 right, 0 of 50 ordinary sentences acted on), the human's recordings 30 of 30, and 367 older sentences give the same result as before.
- `ruff check .` clean and `pytest` 773 passed. No new packages.
- Needs hardware check: a real microphone, and how the numbers look on screen.

## 2026-12-26 | T21 — Stress tests for speed
- The human asked for heavy testing. The live log showed three failed commands that took 3 to 5 seconds, against a usual 0.16. The cause was fixed waiting times.
- Fixed: a frozen window blocked Ultron for over a minute (now 0.3 s), number tags on a crowded page took 5.4 s (now 0.35 s), clicks on a very long page took 0.72 s (now 0.08 s), "not found" took 2 s (now 0.4 s when nothing is loading), and waiting for an app that does not close took 5 s (now about 2 s).
- Fixed: "click minimize", "maximize" and "close" failed in a browser, because the title bar was taken for something covering them. Now 5 of 5.
- Safety: a "Yes" or "OK" that is not a real button was not checked for delete questions. Found by random sentences, fixed, then 3,746 new sentences with no crash and no dangerous click.
- 180 rounds without growing memory. With 6 of 16 threads busy, a click takes 0.18 s.
- Tried and taken out: loading both models at once. The speech library fails.
- Unchanged: 367 older sentences, blind set 4 (72 and 67 of 100), the human's recordings 30 of 30, browser 26 of 26, Calculator and File Explorer 7 of 7.
- `ruff check .` clean and `pytest` 788 passed. No new packages.
- Needs hardware check: looking while talking, with a real key press and microphone.

## 2026-12-27 | T21 — README brought up to date
- "How it works" rewritten in the README: listening, understanding, checking, and how clicking finds things. The diagram now includes the meaning model and reading the screen while talking.
- Corrected: the frozen window was still blocking after 45 seconds, when the test was stopped. The entry above said "over a minute", which was not measured.
- Corrected: Esc was already checked live by the human before T18 was merged. The README still listed it as tested only by code.
- Corrected: who wrote what. Gemini built T00 to T07, and Claude the code from T08 on.
- No code changed.

## 2026-12-27 | T19 to T21 merged
- Merged into `main` after `APPROVED T21`.
- Still open: the checks under "Needs hardware check" in `docs/HANDOFF.md`, and the demo recording.

## 2026-12-27 | T22 — The save question, and fixes from a live test
- Created branch `task/T22-save-question` from `main`.
- Live, by the human: clicking "Don't save" by name worked. These failed: "write how are you", "write how are you in Notepad", "Gatorade of Notepad" (get rid of), typing into a new window, and noticing the save question.
- At least one unsaved Notepad tab was thrown away by the human's confirmed "Don't save". Ultron did not say which text it was. The contents are not known. The 8 tabs that are left all date from before that day.
- Fixed: the save question, typing that started too early, "write ...", "write ... in Notepad", and "get rid of" when misheard. "Right, ..." asks if it means "write".
- Checked on real Notepad windows opened by the test: the same conversation, cancel, two windows with unsaved text, and an empty window all behave. Typing with a busy processor: 16 of 16 exact, 5 of 8 before. The human's window and tabs were not touched.
- "Save", "don't save" and "cancel" with two computer voices, clean and noisy: 28 of 28 after the fix, 24 before. Not a blind result.
- Unchanged: 367 older sentences, blind set 4 (72 and 67 of 100), the clicks set, hands-free, the human's recordings 30 of 30, browser 26 of 26, Calculator and File Explorer 7 of 7. 3,665 random sentences gave no crash and no dangerous click.
- Typing into a new window now takes about 0.75 seconds, 0.3 more than before.
- `ruff check .` clean and `pytest` 825 passed. No new packages.
- Needs hardware check: the same conversation with a real microphone.

## 2026-12-30 | T23 — Safety review fixed
- Created branch `task/T23-safer-buttons` from `task/T22-save-question`, which is not merged yet.
- Confirmed on the real PC first, typing only "hello": Git Bash, Python in a console, PowerShell ISE, the Run box and VS Code all took the text and Enter. On a test page, 15 of 16 risky buttons were clicked at once, with the key and hands-free.
- 15 failing tests were added before the change.
- After the change, in the same windows: the four terminals and the Run box refuse both. VS Code takes text and asks before Enter. Of the 16 buttons, 14 are refused and 2 ask. Search, Next, Play and Downloads are still clicked at once.
- Not tested for real, because they are not installed: Cursor, PuTTY, WezTerm and Alacritty. They are covered by tests with pretend windows.
- Questions, before and after: everyday list of 66 clicks 5 and 15 (written before the rules). Ten public pages that were not used for the design, 1,101 clickable things: 206 and 266. Six pages used for the design, 591 things: 81 and 110. The page lists are not in the repository, because they show the area where they were recorded.
- Unchanged: blind set 4 (72 and 67 of 100), the clicks set, hands-free, the human's recordings 30 of 30, and 401 older sentences.
- The browser check (26 of 26) now needs a "yes" for its made-up buttons and "#" links. Calculator and File Explorer 7 of 7.
- The Windows user name and folder in SYSTEM_CHANGES are replaced by a neutral path. Older commits still show them.
- `docs/DEMO.md`: a 60 second demo script.
- `ruff check .` clean and `pytest` 905 passed. No new packages.
- Needs hardware check: hands-free with a real microphone, and the demo.

## 2027-01-01 | T22 and T23 merged
- Merged into `main` after the human said "push".
- Not tried live yet: the save question, hands-free asking before Enter, and the demo.
