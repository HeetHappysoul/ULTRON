# Handoff

- **Current task:** T08 — voice assistant (contains T07, which was never merged to `main`)
- **Branch:** `task/T08-voice-assistant` (from `main` at `bdbd715`, with `task/T07-stt` merged in)
- **Done:** Always-running assistant (talk key, hands-free, typed), spoken replies, everyday wording, yes/no questions, timers, voice evaluation with two blind sets. 416 tests pass.
- **Exact next step:** Human runs the live test below, then `APPROVED T08`.
- **Waiting on:** Live microphone, speaker and `--live` test by the human.
- **Open questions:** Fixed phrases miss about a third of new wordings. A small local model that suggests one of the allowed actions could help, but needs a new download and approval.
- **Updated:** 2026-12-26 +05:30

## Needs hardware check
1. `.venv\Scripts\python -m ultron`: hold Right Ctrl, say "what time is it", let go. It should answer aloud.
2. Press the key while it is talking. It should go quiet at once.
3. `.venv\Scripts\python -m ultron --live`: "open Notepad and type hello world", "turn the volume down", "take a screenshot", "minimize this window".
4. "Close this window", then "no". Then again with "yes" on an unsaved Notepad file. It should offer to save.
5. During a long "type ..." command, press Esc. Typing should stop.
6. `--hands-free`: talk normally for a minute (nothing should happen), then "Ultron, what time is it".
