# Handoff

- **Current task:** T06 — Push-to-talk recording
- **Branch:** `task/T06-push-to-talk`
- **Done:** Addressed `CHANGES T06`: `PushToTalk.press()` clears `cancel_event`; `HotkeyListener` only enqueues `"press"`/`"release"`/`"cancel"` onto `queue.Queue`; added `PTTWorker` thread in `src/ultron/audio.py` (used in `--record` with `ignore_idle_cancel=True`); updated `tests/test_hotkeys.py`, `tests/test_audio.py`, and `docs/`; verified `ruff` + `pytest` pass and pushed `task/T06-push-to-talk`.
- **Exact next step:** Human runs live mic/PTT checklist; merge `task/T06-push-to-talk` into `main` and push `main` upon `APPROVED T06`, or apply further fixes on `CHANGES T06: <notes>`.
- **Waiting on:** Review / human live test (`APPROVED T06` or `CHANGES T06: ...`)
- **Open questions:** None
- **Updated:** 2026-12-14 11:10 +05:30
