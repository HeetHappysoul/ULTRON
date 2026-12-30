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

## 2026-12-13 | T03 | Rule router negation, type extraction, and CLI JSON shape
- **Choice:** Check negation prefixes (`dont`, `do not`, `never mind`, `never`, `cancel`, `stop`) at whole-word/phrase boundaries after edge filler removal, before checking `DEFAULT_RULES` or templates.
- **Why:** Prevents negated commands (like `"don't close the tab"`) from matching rules while still allowing `"type don't forget milk"` (which starts with `"type"`) and preventing false positives on words like `"stopwatch"`.
- **Choice:** Extract `"type <text>"` from the original input after stripping only leading fillers and `"type"`, then trimming whitespace and at most one trailing `"."`.
- **Why:** Preserves original case, punctuation, and trailing words like `"please"` in typed text while stripping speech-to-text trailing periods.

## 2026-12-13 | T04 | Config immutability, focus polling deadline, and dry-run CLI isolation
- **Choice:** Store `[executor].browser_titles` as `tuple[str, ...]` and `[apps]` as `MappingProxyType[str, AppEntry]`, and reject `bool` values when validating `int`/`float` config fields.
- **Why:** Keeps `Config` deeply immutable and avoids Python's `isinstance(True, int)` pitfall.
- **Choice:** Poll `WaitForeground` up to `deadline = start + focus_timeout_s` with `remaining <= 1e-9` tolerance and a bounded `max_polls` cap, checking `cancel_event` before each poll as well as before each step.
- **Why:** Prevents IEEE-754 float drift from causing an extra tiny sleep and keeps polling strictly bounded even with custom clocks.
- **Choice:** Force `dry_run=True` with a failing `_DryRunOnlyBackend` inside `ultron.executor` CLI.
- **Why:** Guarantees the dry-run CLI can never call OS backend methods regardless of `config.toml` edits.

## 2026-12-13 | T05 | Process-based browser check, chunked typing, and lazy Win32 imports
- **Choice:** Replace `[executor].browser_titles` with `browser_processes` (`chrome.exe`, `msedge.exe`, `brave.exe`, `firefox.exe`) and check `foreground_process()` in `RequireBrowser`.
- **Why:** Window titles can be spoofed by document names (e.g., `"Brave new world.txt - Notepad"`), whereas the foreground PID's executable name identifies the real application.
- **Choice:** Lazy-import `win32api`, `win32con`, `win32gui`, `win32process`, and `pynput.keyboard` inside `WindowsBackend.__init__`, and use `PROCESS_QUERY_LIMITED_INFORMATION` + `GetModuleFileNameEx` returning `""` on any error.
- **Why:** Keeps `ultron.win_backend` importable on Linux CI and prevents crashes when querying protected or inaccessible foreground windows.
- **Choice:** Chunk `TypeText` into 16-character slices, checking `cancel_event` before each subsequent chunk.
- **Why:** Allows mid-typing cancellation on long strings without waiting for the entire string to finish.

## 2026-12-14 | T05 | Terminal typing guard and original-case YouTube query extraction
- **Choice:** Check `foreground_process()` against `[executor].no_type_processes` inside `RequireAnyWindow`, after confirming a non-empty title.
- **Why:** Prevents `type_text` from typing into active shell/terminal windows (`windowsterminal.exe`, `powershell.exe`, `pwsh.exe`, `cmd.exe`, `conhost.exe`).
- **Choice:** Extract YouTube queries from the original input (after leading-filler removal and stripping one trailing `"."`), falling back to the normalized query when trailing fillers or formatting prevent an original-text match.
- **Why:** Preserves punctuation and casing such as `"lofi & chill"` and `"AC/DC"` while maintaining support for trailing filler words like `"please"`.

## 2026-12-14 | T06 | Push-to-talk clock-based auto-stop and lazy Windows audio/hotkey imports
- **Choice:** Expose `PushToTalk.check_timeout()` using the injected `clock` rather than a wall-clock `threading.Timer`, and keep `MicSource`/`HotkeyListener` Windows imports (`sounddevice`, `winsound`, `pynput`) lazy inside runtime methods/`__init__`.
- **Why:** Enables deterministic, sleep-free tests of `max_duration_s` auto-stop on fake clocks and ensures Linux CI imports and runs all unit tests cleanly without audio hardware or an X display.
- **Choice:** Pin `numpy==2.4.6` (`>=3.11`) and `sounddevice==0.5.6; sys_platform == "win32"`.
- **Why:** `numpy 2.5.x` requires Python `>=3.12`, whereas the project targets Python 3.11.

## 2026-12-14 | T06 | Queue-decoupled HotkeyListener -> PTTWorker and scoped Esc cancellation
- **Choice:** Decouple `HotkeyListener` so callbacks only enqueue `"press"`, `"release"`, and `"cancel"` onto a `queue.Queue`, processed sequentially on a dedicated `PTTWorker` thread.
- **Why:** Keeps global keyboard hook callbacks instantaneous on Windows so OS hook timeouts never drop key events.
- **Choice:** Clear `cancel_event` at the start of `PushToTalk.press()` and configure `PTTWorker(..., ignore_idle_cancel=True)` in `--record`.
- **Why:** Ensures `Esc` cancels only an active recording/command rather than permanently disabling subsequent push-to-talk presses, and ignores `Esc` when not recording in `--record`.

## 2026-12-14 | T07 | Moonshine v2 Small Streaming on CPU instead of Whisper
- **Choice:** Use `moonshine-voice` (`small_streaming`, English) on CPU with `MOONSHINE_VOICE_CACHE` pointing to the project's `models/` folder instead of Whisper / `faster-whisper`.
- **Why:** Higher accuracy for short commands, much faster CPU inference, keeps GPU free for downstream local LLM work, and avoids CUDA/cuDNN dependencies.
- **Choice:** Play the 880 Hz start beep synchronously (`thread.join()`) before starting `MicSource` in `PushToTalk.press()`, and add `KeyboardInterrupt` handling (`"Stopped."`, exit 130) across all CLIs.
- **Why:** Prevents the start beep from leaking into recorded WAV clips and ensures clean `Ctrl+C` shutdown without tracebacks.

## 2026-12-25 | docs | MIT licence
- **Choice:** Release the project's own code under MIT.
- **Why:** Short, permissive and widely understood. Dependencies are installed separately by pip and not copied into the repo. `pynput` is LGPLv3, so its own terms still apply if it is ever bundled into a packaged app.

## 2026-12-26 | T08 | Near matches run only when safe, and otherwise ask
- **Choice:** After exact phrases fail, compare with known phrases (`difflib`). A close match runs only if it scores at least 0.84, clearly beats every other action, and is not risky. Risky or weaker matches (0.72 and up) become a yes/no question. Sentences with words like "delete" or "shut down" are never matched by closeness.
- **Why:** During testing "delete everything" was close enough to "select everything" to run. Similar letters do not mean similar intent.
- **Trade-off:** Some correct commands need a "yes" first.

## 2026-12-26 | T08 | One refusal cancels the whole sentence
- **Choice:** "Open Notepad and don't type anything" and "open Chrome, never mind" do nothing at all.
- **Why:** Doing nothing is easy to fix by asking again. Doing half of a cancelled sentence is not.

## 2026-12-26 | T08 | Closing a window always asks, and uses WM_CLOSE
- **Choice:** Ask every time, refuse for the desktop and terminals, and post `WM_CLOSE` instead of pressing Alt+F4.
- **Why:** Alt+F4 on the desktop opens the Windows shut-down box. `WM_CLOSE` is the same as clicking X, so apps can still offer to save.

## 2026-12-26 | T08 | Windows' own voices for replies
- **Choice:** SAPI through the already installed `pywin32`, on its own thread.
- **Why:** Offline, no new dependency and no download. Pressing the talk key silences it, so Ultron does not hear itself.
- **Trade-off:** It sounds more robotic than a neural voice.

## 2026-12-26 | T08 | Separate cancel flags for recording and for actions
- **Choice:** The recorder and the executor each have their own cancel event.
- **Why:** With one shared flag, the recording thread cleared an Esc press that was meant to stop a running action.

## 2026-12-26 | T08 | Hands-free: find speech by loudness, then check the text for "Ultron"
- **Choice:** Cut the microphone stream into utterances, transcribe each one on this PC, and drop it unless it starts with "Ultron". Off by default.
- **Why:** No extra wake-word model is needed. Dropped speech is not printed, logged or saved.
- **Trade-off:** It uses more CPU than a small wake-word model, and it has only been tested with computer voices.
- **Choice:** Give the speech model a list of expected names (`set_keyterms`).
- **Why:** In a 40-sentence test, wake-ups in a quiet recording went from 18/20 to 20/20. On normal commands it made no clear difference.

## 2026-12-26 | T09 | Installed apps come from the Start menu list, never from speech
- **Choice:** Read `shell:AppsFolder` at start-up and launch by the app ID Windows gives. Speech can only pick an entry from that list. Leave out installers, web links and documents.
- **Why:** No path or command can be spoken. "Uninstall Node.js" is a normal entry in that list, and opening it starts the uninstaller.
- **Trade-off:** Apps installed while Ultron is running are found after a restart.

## 2026-12-26 | T09 | Match windows to apps by ID and program, never by title
- **Choice:** Compare the window's app ID first, then the packaged process ID, the program path, and last the program's own description.
- **Why:** Any page or document can put "Brave" in a title. An explicit ID also keeps web apps apart from the browser that runs them.

## 2026-12-26 | T09 | Closing by name asks, then checks
- **Choice:** Say how many windows are open, ask, post `WM_CLOSE` to each, and check that they closed. Never force an app to end. Terminals are refused.
- **Why:** A forced end loses unsaved work. If a window stays open, Ultron says so and does not claim success.

## 2026-12-26 | T09 | Near matches for installed apps always ask
- **Choice:** Only the apps in `config.toml` can open on a near match. A misheard or shortened name from the longer list becomes a question.
- **Why:** With about 100 names, a wrong near match is much more likely.

## 2026-12-26 | T10 | Find text boxes with UI Automation, not screenshots
- **Choice:** Use Windows UI Automation through `uiautomation==2.0.29`, and only for the window in front.
- **Why:** It gives each box's real name, so no picture-reading model is needed. On this PC, Brave and Chrome showed the text boxes on web pages without any extra setting.
- **Choice:** Ask for all text boxes in one call, using the package's internal client.
- **Why:** Walking the screen with the package's normal calls took up to 1.7 s on a web page. One call took about 0.1 s.
- **Trade-off:** It uses a private part of the package, so the version is pinned.

## 2026-12-26 | T10 | The last word must name a box
- **Choice:** "Type hello in the search box" looks for a box. "Type see you in the office" is typed word for word.
- **Why:** Otherwise ordinary sentences with "in the ..." could not be dictated.
- **Trade-off:** You must say "box", "bar" or "field".

## 2026-12-26 | T10 | The address bar is matched last
- **Choice:** Try the boxes on the page first, then the browser's address bar.
- **Why:** Browsers call it "Address and search bar", so "the search box" would fit it on every website.

## 2026-12-26 | T10 | Check while typing and after
- **Choice:** Refuse password boxes and terminals. Stop if another window comes to the front. Read the box afterwards, and stop before pressing Enter if the text is not there.
- **Why:** Keys go wherever the cursor is. A pop-up in the middle of a sentence would receive the rest of it.

## 2026-12-26 | T11 | A model that compares meanings, not one that writes commands
- **Choice:** EmbeddingGemma 300M (4-bit, 200 MB) through the installed `moonshine-voice`. It is asked only when the fixed phrases fail, and it can only point at a known example.
- **Why:** It cannot invent an action, needs no new package and runs on the CPU. Needle 3 (35 MB) writes commands itself, and an independent test found 61% of its high-confidence answers wrong.
- **Result:** Blind test 3, same code: 67 of 100 commands understood without it, 79 with it. No reaction to ordinary talk. The pass mark was set before the test.
- **Trade-off:** About 335 MB of memory. It does not pick out names or text, so rules do that.

## 2026-12-26 | T11 | Rules stop "don't" before the model
- **Choice:** Sentences with words like "don't", "not" or "never" never reach the model.
- **Why:** Meaning scores ignore negation. "Don't lock the computer" scored 0.91 for "lock computer".

## 2026-12-26 | T11 | Teach it what Ultron cannot do
- **Choice:** Compare every sentence with ordinary talk and impossible requests as well ("turn off the lights"). A command must clearly beat them.
- **Why:** Without those, the nearest thing Ultron can do always wins, however far away it is.

## 2026-12-26 | T11 | Never do half of a sentence
- **Choice:** Sentences with "and" or "then" are only accepted when every part is understood.
- **Why:** In blind test 3, a question about the date and the battery was answered with only the battery, without saying so.

## 2026-12-26 | T12 | Beep when the microphone is on, not before
- **Choice:** Open the microphone, wait until sound arrives, beep, then drop everything recorded up to the end of the beep. This replaces the T07 order (beep first, then open).
- **Why:** The first live test showed the flaw. The beep told people to speak while the microphone was still opening.
- **Trade-off:** The beep comes slightly later after the key press.

## 2026-12-26 | T12 | F8 as the talk key
- **Choice:** `f8` instead of `ctrl_r`. A misspelled key in the config is now an error at start-up.
- **Why:** The human already uses Right Ctrl for another voice app, so one press started both. Alt opens menus, Caps Lock switches capitals, and holding Shift triggers a Windows prompt.
- **Trade-off:** F8 still reaches the app in front. In VS Code it jumps to the next problem.

## 2026-12-26 | T12 | Log how a recording sounded, never the sound
- **Choice:** Add microphone opening time, length and loudness to the timing log, and point out very quiet recordings.
- **Why:** In the first live test, commands felt slow and were misheard, but the log could only show that transcription was fast.

## 2026-12-26 | T12 | No hints for every installed app (tried and removed)
- **Choice:** Give the speech model only the names in `config.toml`.
- **Why:** Adding short names of all installed apps got "Paint" right 7 of 12 times instead of 5 in heavy hiss, but four older voice sets got worse in clean audio. Typing into boxes fell from 30 to 27 of 32.

## 2026-12-26 | T13 | A misheard answer keeps the question
- **Choice:** If the reply to a yes/no question is not understood, ask again, at most twice. Repeating the command or saying "close it" also counts as yes.
- **Why:** In the live test "yes" was heard as "Thank you." and "He is.". The question was dropped after the first one, so the clear "Yes." that followed did nothing.

## 2026-12-26 | T13 | Compare misheard app names by sound
- **Choice:** After spelling fails, compare rough sounds, where P/B, T/D, K/G and V/W are close and a final T or D may be missing. Always ask.
- **Why:** "Paint" was heard as "Bain". By spelling they have little in common.
- **Trade-off:** It cannot help when a different word is heard, such as "page" for "Paint".

## 2026-12-26 | T13 | Set the microphone up once, record only while the key is held
- **Why:** Setting it up on every press took 375 to 641 ms in the live test.

## 2026-12-26 | T13 | A lone verb that is repeated is a false start
- **Why:** "Close. Go ahead and close the calculator" would have closed the window in front as well.

## 2026-12-26 | T13 | Choose the next speech model on the user's own recordings
- **Choice:** Record 30 short sentences with `evaluation/record_my_voice.py` and score each model on them. Recordings stay on the PC.
- **Why:** Computer voices score 30 of 30 with today's model, so they cannot show an accent problem. A study of Indian English (Svarah, 2023) found 8.3 errors per 100 words for Whisper medium and 13.6 for Whisper base, but it did not test Moonshine or short commands.

## 2026-12-26 | T14 | Add a pause after every recording
- **Choice:** Add 0.4 s of silence before transcribing, and keep recording for 0.2 s after the key is released.
- **Why:** The model needs a pause to finish the last word. On 30 real recordings the score went from 19 to 29. 0.3 s and 0.6 s of silence worked equally well.
- **Trade-off:** Each reply comes 0.2 s later.

## 2026-12-26 | T14 | Correction: the accent was not the main cause
- **What was wrong:** T13 blamed an Indian English accent for "Paint" heard as "Bain". Most of it was the missing pause. With realistic endings, an American computer voice also fell to 28 of 100 right on blind set 3, and rose to 62 with the pause.
- **Why it was missed:** Computer voices end with a natural pause, so the voice test never showed the fault. The test now cuts it off.
- **What stays:** The T13 changes are still useful for the words that are misheard, so they were kept.
- **Not needed now:** A bigger speech model. No download was made.

## 2026-12-26 | T15 | "Search for" uses the site in front
- **Choice:** If the browser shows YouTube, GitHub or Google, "search for ..." searches there in the same tab. Naming a place ("Google ...", "search the web for ...") still opens Google.
- **Why:** In the live test, "open YouTube" and then "search for lofi music" opened Google in a new tab.
- **How:** Read the address bar, compare the exact site name, and type the search address. The address is not logged. If anything is unclear, open the search in a new tab as before.
- **Trade-off:** Only three sites, because their search addresses are known for sure.

## 2026-12-26 | T15 | Bring an opened app forward
- **Choice:** If an app has opened behind other windows for half a second, bring it to the front. After two seconds, say that it is open but hidden.
- **Why:** In the live test, Paint opened behind and Ultron waited five seconds before replying.

## 2026-12-26 | T16 | Listen a second time, but only when the first made no sense
- **Choice:** Transcribe the same recording again with command words as strong hints (`keyterm_boost` 4). Use the result only if it is a valid command.
- **Why:** The same hints made ordinary sentences worse when they were always on. Used only after a failure, they fixed 11 of 19 failed clips, and none of 44 ordinary sentences caused a reaction. At strength 6 the model began to invent words.
- **Limits:** Never used for a yes or no, never used to wake Ultron, and risky actions ask first.

## 2026-12-26 | T16 | Your own words
- **Choice:** `your_words` in `config.toml`, for words that are often misheard. Kept short on purpose.

## 2026-12-26 | T16 | Send characters, not key presses
- **Why:** With Caps Lock on, "mumbai" was typed as "MUMBAI", and a web address in capitals broke the YouTube search. Found on real windows. The simulated tests could not show it, because they compared text without looking at capitals.

## 2026-12-26 | T16 | Open apps in front
- **Choice:** Tap a key code that no keyboard has just before opening an app.
- **Why:** Windows lets a window come forward only for the program that sent the latest input. Paint opened behind other windows in two live tests.

## 2026-12-26 | T16 | Wait for the page before using the address bar
- **Why:** A new page first shows only "Address and search bar". Ultron typed a search there instead of in the page's search box, and reported success.

## 2026-12-26 | T17 | "Switch to" shows the open window
- **Choice:** Bring an app that is already open to the front. Start it only if it is not running.
- **How:** Tap an unused key code, then ask Windows. Sharing input with the window in front was removed, because Windows refused it whenever a Store app such as Calculator was in front.

## 2026-12-26 | T17 | "Search X in the search bar and enter" is one search
- **Why:** In the live test the end was heard as "search by" and "and dull", and the whole sentence was searched. Searching presses Enter anyway, so the rest can be ignored.

## 2026-12-26 | T18 | Find "Ultron" anywhere, if a real command follows
- **Choice:** Accept the name in the middle of a sentence, and accept words that only sound like it ("I'll run", "all trong"), but only when what follows is a command Ultron understands. Risky actions ask first.
- **Why:** People speak before they call it, and the speech model often mishears the name. In a test from real recordings only 15 of 100 calls were caught. The words were usually there, but not at the start.
- **Safety:** 0 false wake-ups in 221 sentences without the name, including 113 real commands without the name.

## 2026-12-26 | T18 | Listen again only when it might have been called
- **Choice:** If a command follows words that sound a little like the name, listen again: first to the part after the last pause, then to everything, with some silence in front.
- **Why:** The same recording is heard well or badly depending on what comes before it.
- **Changed from T16:** A second listen may now confirm the name, but only when a command follows. It still never answers a yes/no question.

## 2026-12-26 | T18 | Long talk is not background noise
- **Choice:** After 12 seconds without a pause, look for quiet moments between words. If there are some, it is speech: cut it at the quietest point and keep listening. Only steady sound counts as background.
- **Why:** Talk used to raise the background level, so a command spoken right after it was missed.

## 2026-12-26 | T18 | Never show the talk before the name
- **Choice:** In hands-free mode, print only the command.
- **Why:** The rest was not meant for Ultron.

## 2026-12-26 | T19 | An on-screen bar that can never take focus
- **Choice:** Draw the bar with Tk, which comes with Python, on its own thread. It cannot be activated or clicked, and it does not appear in Alt+Tab.
- **Why:** If it took the keyboard focus, "type hello" would type into the bar.
- **Found while testing:** Windows gives focus to the first window of a new program, whatever its style says. It happened in 9 of 10 fresh starts, but never when one program opened several bars, so the first test missed it. The bar is now the program's second window behind a hidden first one: 0 of 10. The test starts a new program for every try.
- **Privacy:** In hands-free mode nothing is shown until Ultron is called, and then only the command.
- **Trade-off:** Display only. It has no buttons, and it appears on the main screen only.

## 2026-12-26 | T20 | Type one letter at a time, then read it back
- **Choice:** Send each letter by itself, 16 ms apart. After typing, read the text at the cursor and report a problem if it differs, including capitals.
- **Why:** Windows 11 Notepad lost and repeated letters that arrived all at once: "Hello World" became "ello ddddd", and Ultron still said it was done. In real Notepad, exact tries were 0 of 6 at 3 ms, 5 of 6 at 6 ms and 6 of 6 at 12 ms.
- **Changed from T16:** T16 sent all letters in one go. It was only tested in a browser, which hid the fault.
- **Trade-off:** 60 letters take about one second. An app that does not let its text be read is still reported as done.

## 2026-12-26 | T20 | Keep the beep in the recording
- **Choice:** Record from the moment the microphone opens, beep included.
- **Why:** The first 0.13 seconds used to be thrown away. When a person spoke at once, only 23 of 30 recorded commands were understood. With the beep left in, 29 or 30 were.

## 2026-12-26 | T20 | Draw the bar as pixels, with motion adapted from Bol
- **Choice:** Draw the bar with numpy and show it in a see-through Windows window. This replaces Tk (T19), which cannot draw soft light. The voice bars and turning border light are adapted from Bol (MIT licence, credited), with other colours and proportions.
- **Focus rule is unchanged:** Never activated, never clicked. Checked in 10 fresh programs: 0 took focus.
- **Cost:** About 18% of one core while listening, and almost nothing while hidden. No new packages.

## 2026-12-26 | T20 | Light the screen edge only while Ultron controls the PC
- **Choice:** The executor gives a signal right before it touches the PC. The edge glows from then until the work ends, for at least 1.4 seconds.
- **Why:** It should mean one thing: Ultron is in control now. It stays dark while listening and in practice mode.
- **Screenshots:** The bar and edge disappear first, so they are not in the picture.

## 2026-12-26 | T20 | Black and white only
- **Choice:** A small black pill with a white line of the real voice while listening, three dots while thinking, and only the reply afterwards. What was heard is shown only when something went wrong. This replaces the coloured bar from earlier the same day.
- **Why:** The human found the colours generic and asked for minimal black. Makers of other voice tools also say such a bar should stay almost invisible.
- **Screen edge:** A black frame with soft shade inside it, instead of coloured light. A thin light line keeps it visible on dark apps. It is drawn once and only its strength changes.
- **Cost:** 5% of one core while listening, 18% before.

## 2026-12-26 | T20 | Mute the PC while the key is held
- **Choice:** Mute the default speaker right after the beep, and bring the sound back when the key is let go. If the user had muted the PC before, it stays muted.
- **Why:** Music and videos would otherwise reach the microphone. The human noticed another voice tool doing this, and Wispr Flow does it on Windows by default.
- **Limits:** Only with the talk key and `--live`. Hands-free listens all the time, so it would keep the PC silent. If Ultron is force-killed while the key is held, the PC stays muted until the mute key is pressed.
- **No new package:** Windows' own sound interface is called directly.

## 2026-12-26 | T21 | Click by the names Windows knows
- **Choice:** Ask Windows UI Automation for everything that can be clicked in the window in front and its open menus, and match the spoken name. No screenshots and no picture model.
- **Why:** About 0.1 seconds, exact positions, no download, and nothing leaves the PC. `uiautomation` was already installed.
- **Limit:** Things an app does not name cannot be clicked by name.

## 2026-12-26 | T21 | What it may click
- **Refused:** names with delete, erase, uninstall, wipe, trash, buy, pay and similar. Also "Yes" or "OK" in a small window that asks about one of those, and Enter or space on such a button. The human's rule is that Ultron cannot delete things.
- **Asks first:** send, submit, remove, sign out, close and similar, buttons without a name, programs, and names that only sound alike.
- **Before the click:** the thing is looked up again, and it must be on top at that point. A browser test clicked a notice that covered a button until this was added.
- **Limit:** This works on English names only. A button with a harmless name that deletes something is not caught.

## 2026-12-26 | T21 | Numbers instead of guessing
- **Choice:** If several things fit, number them and wait. A number alone counts as a command only while the numbers are shown, for 20 seconds, in the same window.

## 2026-12-26 | T21 | Ultron's own Escape
- **Choice:** "Press Escape" marks the key press, and Ultron's Esc listener ignores only that mark.
- **Why:** Otherwise Ultron would cancel itself. Any other Esc still stops it (checked 5 of 5).

## 2026-12-26 | T21 | Close the picker after snapping
- **Choice:** After a snap, press Escape if Windows opens its picker for the other half.
- **Why:** The picker takes the focus, so the next command went to it.

## 2026-12-26 | T21 | Look at the screen while the user is still talking
- **Choice:** With the talk key, Ultron reads the window in front as soon as the key goes down. The result is used once, for up to 10 seconds, in the same window. Every click still checks the place again.
- **Why:** Reading a long page takes up to a second, and browsers describe a page only after being asked. Now that time passes while the user speaks.
- **Limit:** Not in hands-free mode, where there is no key press to start from.

## 2026-12-26 | T21 | Wait only when something may be loading
- **Choice:** 0.4 seconds if nothing is going on, up to 3 seconds after Ultron did something, and 2 seconds for a browser window it has not looked at lately.
- **Why:** A fixed wait of 2 seconds made every "not found" slow.

## 2026-12-26 | T21 | Ask a window if it is alive before reading it
- **Choice:** Send an empty message and give it 0.3 seconds.
- **Why:** Reading a frozen window was still blocking Ultron after 45 seconds, and Esc could not help.

## 2026-12-26 | T21 | Models are loaded one after the other
- **Choice:** Keep start-up at about 2.3 seconds.
- **Why:** Loading both at once was tried, and failed 3 times out of 3 inside the speech library.

## 2026-12-27 | T22 | The save question belongs to the user
- **Choice:** Close windows one at a time. When an app asks to save, stop, name the text, and wait up to 20 seconds for "save", "don't save" or "cancel". Then go on with the next window.
- **Why:** In a live test Ultron closed all Notepad windows at once and only said "it's still open". The user then clicked "Don't save" twice without being told which text each click was about.
- **Safety:** "Yes", "no" and "don't" are not answers to this question. Nothing is clicked if another window came to the front. Outside this question, "click don't save" still asks first and says that the text will be lost.
- **Heard wrong:** "Don't save" was heard as "don't say" in 3 of 4 tries with computer voices. It counts, but only while the question is open.

## 2026-12-27 | T22 | Let a new window settle before typing
- **Choice:** Wait until the text area can be read, then 0.3 seconds more. Only for a window Ultron has just opened.
- **Why:** With a busy processor, 3 of 8 tries lost letters ("ello world"). In a window that had been open for a while, 20 of 20 were exact.

## 2026-12-27 | T22 | "In Notepad" means the one in front, or a new one
- **Choice:** Never bring an older Notepad window forward to type into it. "Open Notepad" also waits for its new window if Notepad was already in front.
- **Why:** The older window may hold the user's notes.

## 2026-12-30 | T23 | Safe names instead of forbidden names
- **Choice:** A button is clicked at once only if its whole name is made of known harmless words, or if Windows says that it only opens a menu. Every other button asks. Words for paying and deleting are still refused.
- **Why:** The old list of bad words let 15 of 16 risky buttons through on a test page: only "Delete" was stopped.
- **Left out on purpose:** "Open" (it could start a downloaded program) and "Print".
- **Refused or asked:** Moving money or losing data is refused. "Book now" and "Revoke" ask, because they are often harmless.

## 2026-12-30 | T23 | Links
- **Choice:** A link to a normal web address is clicked at once. It asks if the address is missing or ends in "#", if a short part of it says "delete", "checkout", "logout" and so on, or if it ends in a program such as .exe. A risky name still counts, whatever the address is.
- **Why:** On ten everyday pages, 443 of 1,101 clickable things were links. Asking for all of them would make browsing useless. With this rule 45 ask, up from 24.

## 2026-12-30 | T23 | Enter
- **Choice:** Blocked in terminals and the Run box. At once in Notepad, WordPad and Word, and in a browser when the cursor is in a search box or on something that may be clicked at once. Everywhere else it asks.
- **Terminals:** Known by program name, and by the kind of window. The second catches any program in a classic console, such as python.exe.
- **Code editors need no list:** they are simply not on the short list of programs where Enter is harmless. File Explorer is not on it either, because its address bar can start programs.
- **Hands-free:** Every "press enter" asks. A search that Ultron does itself still presses Enter in the browser's address bar, because it only sends the address that Ultron has just typed and checked.
