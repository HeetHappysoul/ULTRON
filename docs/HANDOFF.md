# Handoff

- **Current task:** T07 — Speech-to-text with Moonshine (CPU)
- **Branch:** `task/T07-stt`
- **Done:** Implemented T06 extras (start beep before mic, `rms` + `clipped_pct`, `Ctrl+C` `"Stopped."`), `[stt]` config, `src/ultron/stt.py`, and unit tests (`tests/test_stt.py` + updates); updated `README.md` (`Status: T07`), `docs/DECISIONS.md`, and `docs/SYSTEM_CHANGES.md` (`run by human` entries).
- **Exact next step:** Wait for human to run `moonshine-voice` install + model download in PowerShell and report installed version; then verify `moonshine_voice` API, pin version in `pyproject.toml`, run `--file` on `recordings/test.wav` (plus CPU/RAM/model size measurements), run `ruff` + `pytest`, commit, and push.
- **Waiting on:** Human PowerShell execution of `moonshine-voice` install + model download (and `git push origin main` for T06)
- **Open questions:** None
- **Updated:** 2026-12-14 11:32 +05:30
