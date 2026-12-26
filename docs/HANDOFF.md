# Handoff

- **Current task:** T20 — typing fix, black bar, dark screen edge, muting while talking
- **Branch:** `task/T20-glow-bar` (from `task/T19-voice-bar`, which is from `main` at `059d81c`)
- **Done:** Code and tests. 684 tests pass. T00 to T18 are on `main`. T19 is part of this branch.
- **Exact next step:** Human tries it live, then `APPROVED T20`, which covers T19 too.
- **Waiting on:** That live try. After it, the human records a 30 to 60 second demo for the README.
- **Open questions:** Why closing Notepad with two windows failed once. Only one session should work on this repository at a time.
- **Updated:** 2026-12-26 +05:30

## Needs hardware check
1. `.venv\Scripts\python -m ultron --live`: hold F8 and speak at once, without waiting. Nothing should be cut off.
2. Say "open Notepad and type hello world". The text must be exact, and the edge of the screen should turn dark while it works.
3. Say "close Notepad" with two windows open. If one stays open, it should come to the front.
4. Say "take a screenshot". The bar and the dark edge must not be in the picture.
5. Play music and hold F8. The music should go silent, and come back when you let go.
