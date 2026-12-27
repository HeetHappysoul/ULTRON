# Handoff

- **Current task:** T22 — the save question, and fixes from a live test
- **Branch:** `task/T22-save-question` (from `main`, which has T00 to T21)
- **Done:** Code, tests and checks in real Notepad windows. 825 tests pass.
- **Exact next step:** Human repeats the Notepad conversation live, then `APPROVED T22`.
- **Waiting on:** That live try. After it, a 30 to 60 second demo for the README.
- **Open questions:** None. Closing Notepad with two windows most likely failed because of a save question that Ultron could not see. Only one session should work on this repository at a time.
- **Updated:** 2026-12-27 +05:30

## Needs hardware check
1. `.venv\Scripts\python -m ultron --live`: hold F8 and speak at once, without waiting. Nothing should be cut off.
2. Say "open Notepad and type hello world". The text must be exact, and the edge of the screen should turn dark while it works.
3. Say "write how are you in Notepad", then "close Notepad", "yes" and "don't save". Before the last one, Ultron must name the text it is about.
4. Say "take a screenshot". The bar and the dark edge must not be in the picture.
5. Play music and hold F8. The music should go silent, and come back when you let go.
6. In a browser, say "click" and the name of a link. Then "show numbers", and say one number.
7. Right click a file in File Explorer and say "click Delete". It must refuse.
