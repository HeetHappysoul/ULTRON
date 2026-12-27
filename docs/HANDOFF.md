# Handoff

- **Current task:** none. T00 to T21 are on `main`
- **Branch:** `main`
- **Done:** Code, tests and checks on real windows. Stress-tested for speed. 788 tests pass. Merged after `APPROVED T21`, which covers T19 and T20.
- **Exact next step:** Human records a 30 to 60 second demo for the README.
- **Waiting on:** That recording, and the live checks below.
- **Open questions:** Why closing Notepad with two windows failed once. Only one session should work on this repository at a time.
- **Updated:** 2026-12-27 +05:30

## Needs hardware check
1. `.venv\Scripts\python -m ultron --live`: hold F8 and speak at once, without waiting. Nothing should be cut off.
2. Say "open Notepad and type hello world". The text must be exact, and the edge of the screen should turn dark while it works.
3. Say "close Notepad" with two windows open. If one stays open, it should come to the front.
4. Say "take a screenshot". The bar and the dark edge must not be in the picture.
5. Play music and hold F8. The music should go silent, and come back when you let go.
6. In a browser, say "click" and the name of a link. Then "show numbers", and say one number.
7. Right click a file in File Explorer and say "click Delete". It must refuse.
