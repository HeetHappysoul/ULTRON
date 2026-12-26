# Handoff

- **Current task:** T19 — on-screen bar
- **Branch:** `task/T19-voice-bar` (from `main` at `059d81c`, which contains T00 to T18)
- **Done:** The bar and its tests. 661 tests pass. T18 and everything before it is on `main`.
- **Exact next step:** Human tries the bar live, then `APPROVED T19`.
- **Waiting on:** That live try. After it, the human records a 30 to 60 second demo for the README.
- **Open questions:** Only one session should work on this repository at a time. `main` was once pushed from another session.
- **Updated:** 2026-12-26 +05:30

## Needs hardware check
1. `.venv\Scripts\python -m ultron --live`: hold F8 and speak. The bar should show "Listening" and move with your voice, then show what was heard and the reply.
2. Say "open Notepad and type hello world". The text must go into Notepad while the bar is showing.
3. Say "close Notepad". The bar should show the question until you answer.
4. `--hands-free`: talk without saying "Ultron". The bar should stay away.
