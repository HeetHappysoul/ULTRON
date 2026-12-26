# Handoff

- **Current task:** T10 — type into a named text box (step 2 of the offline-model plan)
- **Branch:** `task/T10-type-into-box` (on top of T09 and T08; none is merged)
- **Done:** T08 voice assistant, T09 apps by name, T10 typing into a named box. 505 tests pass.
- **Exact next step:** Human runs the live test below, then `APPROVED T08`, `APPROVED T09` and `APPROVED T10`. The human asked to stop after step 2.
- **Waiting on:** Live microphone, speaker and `--live` test by the human.
- **Plan:** 1 apps by name (done), 2 type into a named box (done), 3 compare small local models (needs approval for downloads), 4 connect the best one behind the fixed rules, 5 on-screen voice bar, 6 new blind test, demo and merge.
- **Updated:** 2026-12-26 +05:30

## Needs hardware check
1. `.venv\Scripts\python -m ultron`: hold Right Ctrl, say "what time is it", let go. It should answer aloud.
2. Press the key while it is talking. It should go quiet at once.
3. `.venv\Scripts\python -m ultron --live`: "open Paint", then "close Paint" and "yes".
4. Type something in a new Notepad file, then "close Notepad" and "yes". Notepad should not lose the text.
5. "Open Notepad and type hello world", "turn the volume down", "take a screenshot".
6. In Brave on youtube.com: "type lofi music in the search box". Then the same with "and press enter". Then "type github.com in the address bar".
7. Say "type hello in the password box" on a login page. It should refuse.
8. During a long "type ..." command, press Esc. Typing should stop.
9. `--hands-free`: talk normally for a minute (nothing should happen), then "Ultron, what time is it".
