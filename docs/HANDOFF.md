# Handoff

- **Current task:** T09 — open and close any installed app by name (step 1 of the offline-model plan)
- **Branch:** `task/T09-apps-by-name` (from `task/T08-voice-assistant`; neither is merged)
- **Done:** T08 voice assistant, plus apps by name. 464 tests pass.
- **Exact next step:** Human runs the live test below, then `APPROVED T08` and `APPROVED T09`.
- **Waiting on:** Live microphone, speaker and `--live` test by the human.
- **Plan:** 1 apps by name (done), 2 type into a named box (needs approval for `uiautomation`), 3 compare small local models (needs approval for downloads), 4 connect the best one behind the fixed rules, 5 on-screen voice bar, 6 new blind test, demo and merge.
- **Updated:** 2026-12-26 +05:30

## Needs hardware check
1. `.venv\Scripts\python -m ultron`: hold Right Ctrl, say "what time is it", let go. It should answer aloud.
2. Press the key while it is talking. It should go quiet at once.
3. `.venv\Scripts\python -m ultron --live`: "open Paint", then "close Paint" and "yes".
4. Type something in a new Notepad file, then "close Notepad" and "yes". Notepad should not lose the text.
5. "Open Notepad and type hello world", "turn the volume down", "take a screenshot".
6. During a long "type ..." command, press Esc. Typing should stop.
7. `--hands-free`: talk normally for a minute (nothing should happen), then "Ultron, what time is it".
