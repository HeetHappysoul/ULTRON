# Handoff

- **Current task:** T18 — hearing its name in hands-free mode
- **Branch:** `task/T18-wake-word` (on top of T17, T16, T15, T14, T13, T12, T11, T10, T09 and T08; none is merged)
- **Done:** T08 voice assistant, T09 apps by name, T10 typing into a named box, T11 meaning model. T12 to T18 live fixes. 647 tests pass.
- **Exact next step:** Human runs the live test below, then `APPROVED T08`, `APPROVED T09`, `APPROVED T10`, `APPROVED T11` `APPROVED T12`, `APPROVED T13`, `APPROVED T14`, `APPROVED T15`, `APPROVED T16`, `APPROVED T17` and `APPROVED T18`.
- **Waiting on:** Live microphone, speaker and `--live` test by the human.
- **Plan:** 1 apps by name (done), 2 type into a named box (done), 3 and 4 small offline model behind the fixed rules (done), 5 on-screen voice bar, 6 new blind test, demo and merge.
- **Updated:** 2026-12-26 +05:30

## Needs hardware check
1. `.venv\Scripts\python -m ultron`: hold F8, wait for the beep, say "what time is it", let go. It should answer aloud. (Passed on 26 Dec with the old key.)
2. Press the key while it is talking. It should go quiet at once.
3. `.venv\Scripts\python -m ultron --live`: "open Paint", then "close Paint" and "yes". (Passed on 26 Dec. Paint opened behind other windows, fixed in T15.)
4. Type something in a new Notepad file, then "close Notepad" and "yes". Notepad should not lose the text.
5. "Open Notepad and type hello world", "turn the volume down", "take a screenshot".
6. In Brave on youtube.com: "type lofi music in the search box". Then the same with "and press enter". Then "type github.com in the address bar".
7. Say "type hello in the password box" on a login page. It should refuse.
8. During a long "type ..." command, press Esc. Typing should stop.
9. "Get rid of Paint" and "I'm done with Notepad". Each should ask before closing.
10. `--hands-free`: talk normally for a minute (nothing should happen), then "Ultron, what time is it".
