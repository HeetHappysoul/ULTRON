import json
import queue
import sys
import threading
import time
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from fakes import FakeBackend
from ultron import app
from ultron.app import Session
from ultron.assistant import Assistant
from ultron.config import ConfigError, load_config
from ultron.executor import Executor
from ultron.speech import SapiSpeaker
from ultron.stt import TranscriptResult
from ultron.telemetry import LatencyLogger
from ultron.wake import FRAME_MS, Segmenter, after_wake_word

ROOT = Path(__file__).resolve().parents[1]
CONFIG = load_config(ROOT / "config.toml")


class Clock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


class FakeSpeaker:
    busy = False

    def __init__(self) -> None:
        self.said: list[str] = []

    def say(self, text: str) -> None:
        self.said.append(text)

    def stop(self) -> None: ...

    def close(self, timeout: float = 0) -> None: ...


class World:
    """An assistant wired to fakes, with every call recorded."""

    def __init__(self, *, live: bool = True, **backend: list[str]) -> None:
        self.clock = Clock()
        self.backend = FakeBackend(**backend)
        self.cancel = threading.Event()
        config = replace(CONFIG, executor=replace(CONFIG.executor, dry_run=not live))
        executor = Executor(
            self.backend, config, self.cancel, sleep=self.clock.sleep, clock=self.clock
        )
        self.assistant = Assistant(
            config,
            executor,
            clock=self.clock,
            now=lambda: datetime(2026, 12, 26, 9, 5),
            battery=lambda: (80, False),
        )

    @property
    def acted(self) -> list[tuple[str, tuple[str, ...]]]:
        return [call for call in self.backend.calls if not call[0].startswith("foreground")]


def test_close_window_waits_for_yes() -> None:
    world = World(titles=["Notes - Notepad"], processes=["notepad.exe"])
    assert world.assistant.handle("close this window").status == "ask"
    assert world.acted == []
    assert world.assistant.handle("yes").status == "done"
    assert world.acted == [("window", ("close",))]


@pytest.mark.parametrize("answer", ["no", "never mind", "stop", "nope, leave it"])
def test_a_no_drops_the_question(answer: str) -> None:
    world = World(titles=["Notes"], processes=["notepad.exe"])
    world.assistant.handle("close this window")
    world.assistant.handle(answer)
    world.assistant.handle("yes")
    assert world.acted == []


def test_a_late_yes_does_nothing() -> None:
    world = World(titles=["Notes"], processes=["notepad.exe"])
    world.assistant.handle("close this window")
    world.clock.now += CONFIG.assistant.answer_timeout_s + 1
    world.assistant.handle("yes")
    assert world.acted == []


def test_a_new_command_replaces_the_question() -> None:
    world = World(titles=["Notes"], processes=["notepad.exe"])
    world.assistant.handle("close this window")
    assert world.assistant.handle("mute").status == "done"
    world.assistant.handle("yes")
    assert world.acted == [("hotkey", ("media_volume_mute",))]


def test_second_step_is_skipped_when_the_first_fails() -> None:
    world = World(titles=["Something else"])
    reply = world.assistant.handle("open notepad and type hello")
    assert reply.status == "failed"
    assert "didn't come to the front" in reply.text
    assert world.acted == [("launch", ("notepad.exe",))]


def test_escape_stops_the_remaining_steps() -> None:
    world = World(titles=["Untitled - Notepad"], processes=["notepad.exe"])
    world.cancel.set()
    assert world.assistant.handle("open notepad and type hello").text == "Stopped."
    assert world.acted == []


def test_practice_mode_touches_nothing() -> None:
    world = World(live=False)
    reply = world.assistant.handle("open notepad and type hello")
    assert reply.text == "Practice mode. I would open Notepad and type: hello."
    assert world.backend.calls == []


def test_answers() -> None:
    ask = World().assistant.handle
    assert ask("what time is it").text == "It's 9:05 AM."
    assert ask("what's the date").text == "It's Saturday, 26 December 2026."
    assert ask("how much battery is left").text == "Battery is at 80 percent."
    assert ask("say that again").text == "Battery is at 80 percent."
    assert ask("goodbye").end


def test_visible_actions_are_not_spoken() -> None:
    assert not World().assistant.handle("volume up").speak
    assert World().assistant.handle("open github").speak


def test_timers_finish_and_cancel() -> None:
    world = World()
    world.assistant.handle("set a timer for one minute")
    world.assistant.handle("remind me to stretch in two minutes")
    world.clock.now += 61
    assert world.assistant.announcements() == ["Time's up. Your timer for 1 minute is done."]
    assert world.assistant.handle("how long is left").text == "59 seconds left."
    world.clock.now += 60
    assert world.assistant.announcements() == ["Reminder: stretch."]
    assert world.assistant.handle("cancel the timer").text == "No timers are running."


@pytest.mark.parametrize(
    ("heard", "command"),
    [
        ("Hey Ultron. What time is it?", "What time is it?"),
        ("A Ultron take a screenshot", "take a screenshot"),
        ("Altron, mute", "mute"),
        ("Ultron", ""),
        ("I saw the Ultron film", None),
        ("The electron moves", None),
        ("Neutron star", None),
        ("", None),
    ],
)
def test_wake_word(heard: str, command: str | None) -> None:
    assert after_wake_word(heard) == command


def test_hands_free_ignores_talk_without_the_name() -> None:
    world = World()
    assert world.assistant.handle_ambient("mute") is None
    assert world.assistant.handle_ambient("Ultron").text == "Yes?"
    assert world.assistant.handle_ambient("mute").status == "done"
    assert world.assistant.handle_ambient("mute") is None
    assert len(world.acted) == 1


def _tone(ms: int, level: float) -> np.ndarray:
    samples = np.random.default_rng(1).normal(0, level * 32768, 16 * ms)
    return np.clip(samples, -32768, 32767).astype(np.int16)


def _segments(audio: np.ndarray) -> list[float]:
    segmenter = Segmenter()
    size = segmenter.frame_size
    found = [segmenter.feed(audio[i : i + size]) for i in range(0, len(audio) - size, size)]
    return [len(clip) / 16000 for clip in found if clip is not None]


def test_segmenter_finds_speech_and_ignores_clicks_and_hum() -> None:
    quiet = _tone(1500, 0.001)
    speech = _tone(1000, 0.1)
    lengths = _segments(np.concatenate([quiet, speech, quiet, speech, quiet]))
    assert len(lengths) == 2
    assert all(1.0 < length < 2.2 for length in lengths)
    assert _segments(np.concatenate([quiet, _tone(FRAME_MS * 2, 0.3), quiet])) == []
    assert _segments(_tone(8000, 0.004)) == []


def test_segmenter_hears_the_first_command_in_a_noisy_room() -> None:
    hiss = _tone(1500, 0.01)
    assert len(_segments(np.concatenate([hiss, _tone(1000, 0.15), hiss]))) == 1


def test_segmenter_learns_a_constant_fan() -> None:
    """A loud fan costs at most one long clip. After that it is background."""
    assert len(_segments(_tone(60000, 0.03))) <= 1


def _session(
    world: World, heard: str, tmp_path: Path, again: str | None = None
) -> tuple[Session, FakeSpeaker, list[str]]:
    speaker, shown = FakeSpeaker(), []
    again = again if again is not None else heard
    stt = SimpleNamespace(
        transcribe=lambda _clip: TranscriptResult(heard, "fake", 1.0),
        listen_again=lambda _clip, **_options: TranscriptResult(again, "fake", 1.0),
    )
    session = Session(
        world.assistant,
        speaker,
        stt=stt,
        latency=LatencyLogger(tmp_path, "latency.jsonl"),
        idle_timeout_s=60,
        clock=world.clock,
        out=shown.append,
    )
    return session, speaker, shown


def test_session_logs_timings_but_never_words(tmp_path: Path) -> None:
    session, _speaker, shown = _session(World(), "search the web for my secret", tmp_path)
    session.on_clip(np.zeros(10, dtype=np.int16))
    text = (tmp_path / "latency.jsonl").read_text(encoding="utf-8")
    assert {"stt_ms", "act_ms", "total_ms"} <= set(json.loads(text))
    assert "secret" not in text
    assert "secret" in shown[0]


def test_session_drops_ambient_talk_without_a_trace(tmp_path: Path) -> None:
    session, speaker, shown = _session(World(), "private chat about money", tmp_path)
    assert session.on_clip(np.zeros(10, dtype=np.int16), ambient=True) is None
    assert (speaker.said, shown) == ([], [])
    assert not (tmp_path / "latency.jsonl").exists()


def test_session_switches_off_when_idle_unless_a_timer_runs(tmp_path: Path) -> None:
    world = World()
    session, speaker, _shown = _session(world, "", tmp_path)
    session.on_text("set a timer for two minutes")
    world.clock.now += 90
    session.tick()
    assert not session.ended
    world.clock.now += 31
    session.tick()
    assert speaker.said[-1].startswith("Time's up")
    world.clock.now += 61
    session.tick()
    assert session.ended


class FakeVoice:
    Rate = 0

    def __init__(self) -> None:
        self.spoken: list[tuple[str, int]] = []
        self.talking = threading.Event()
        self.finish = threading.Event()

    def Speak(self, text: str, flags: int) -> None:
        self.spoken.append((text, flags))
        if text:
            self.talking.set()

    def WaitUntilDone(self, _ms: int) -> bool:
        return self.finish.wait(0.01)


@pytest.mark.skipif(sys.platform != "win32", reason="uses Windows COM")
def test_speaker_can_be_interrupted() -> None:
    voice = FakeVoice()
    speaker = SapiSpeaker(voice_factory=lambda: voice)
    assert speaker.wait_ready()
    speaker.say("a long answer")
    speaker.say("still waiting")
    assert voice.talking.wait(2)
    assert speaker.busy
    speaker.stop()
    speaker.close(timeout=2)
    assert not speaker.busy
    assert [text for text, _flags in voice.spoken] == ["a long answer", ""]


def test_missing_voice_is_reported_not_raised() -> None:
    def _broken() -> None:
        raise OSError("no voice")

    speaker = SapiSpeaker(voice_factory=_broken)
    assert not speaker.wait_ready()
    speaker.say("hello")
    assert not speaker.busy


def test_typed_session_from_the_command_line(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "stdin", iter(["open notepad\n", "goodbye\n"]))
    assert app.main(["--text", "--quiet", "--config", str(ROOT / "config.toml")]) == 0
    out = capsys.readouterr().out
    assert "I would open Notepad" in out
    assert "Goodbye." in out


class FakeKeys:
    """Replaces the keyboard hook: plays a script of key events once started."""

    script: tuple[str, ...] = ()

    def __init__(self, _key: str, events: object, cancel: threading.Event) -> None:
        self.events, self.cancel = events, cancel

    def __enter__(self) -> None:
        for event in self.script:
            if event == "release":
                time.sleep(0.04)  # Hold longer than one tick of the Windows clock.
            self.events.put(event)

    def __exit__(self, *_exc: object) -> None: ...


class FakeMic:
    latest = np.empty(0, dtype=np.int16)

    def __init__(self, *_args: object) -> None: ...

    def prepare(self) -> None: ...

    def close(self) -> None: ...

    def start(self) -> None: ...

    def stop(self) -> np.ndarray:
        return np.ones(16000, dtype=np.int16)

    def wait_ready(self, _timeout: float) -> bool:
        return True



def _loop_config() -> object:
    audio = replace(CONFIG.audio, beep=False, min_duration_s=0.001)
    return replace(CONFIG, audio=audio)


def _scripted_stt(session: Session, lines: list[str]) -> None:
    heard = iter(lines)
    session._stt = SimpleNamespace(
        transcribe=lambda _clip: TranscriptResult(next(heard), "fake", 1.0),
        listen_again=lambda _clip, **_options: TranscriptResult("", "fake", 1.0),
    )


def test_push_to_talk_loop(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    world = World()
    session, speaker, _shown = _session(world, "", tmp_path)
    _scripted_stt(session, ["mute", "goodbye"])
    monkeypatch.setattr(app, "MicSource", FakeMic)
    monkeypatch.setattr(app, "HotkeyListener", FakeKeys)
    monkeypatch.setattr(FakeKeys, "script", ("press", "release") * 2)
    looks: list[int] = []
    monkeypatch.setattr(session.assistant, "look_ahead", lambda: looks.append(1))
    app.run_push_to_talk(session, _loop_config(), world.cancel)
    assert looks  # The screen is read while the key is held.
    assert world.acted == [("hotkey", ("media_volume_mute",))]
    assert speaker.said == ["Goodbye."]


def test_escape_after_speaking_drops_the_command(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    world = World()
    session, _speaker, shown = _session(world, "mute", tmp_path)

    class _EscAtOnce(FakeMic):
        def stop(self) -> np.ndarray:
            world.cancel.set()  # Esc lands just as the key is released.
            world.clock.now += 61  # Lets the idle limit end the loop.
            return super().stop()

    monkeypatch.setattr(app, "MicSource", _EscAtOnce)
    monkeypatch.setattr(app, "HotkeyListener", FakeKeys)
    monkeypatch.setattr(FakeKeys, "script", ("press", "release"))
    app.run_push_to_talk(session, _loop_config(), world.cancel)
    assert world.acted == []
    assert not any(line.startswith("You:") for line in shown)


def test_hands_free_loop(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    world = World()
    session, speaker, shown = _session(world, "", tmp_path)
    _scripted_stt(session, ["mute", "Ultron, mute", "Ultron, goodbye"])

    class _Stream:
        def __init__(self, _rate: int, size: int) -> None:
            self.frames: queue.Queue[np.ndarray] = queue.Queue()
            quiet, speech = _tone(1500, 0.001), _tone(1000, 0.1)
            audio = np.concatenate([quiet, speech, quiet, speech, quiet, speech, quiet])
            for start in range(0, len(audio) - size, size):
                self.frames.put(audio[start : start + size])

        def __enter__(self) -> "_Stream":  # noqa: PYI034 - test double
            return self

        def __exit__(self, *_exc: object) -> None: ...

    monkeypatch.setattr(app, "MicStream", _Stream)
    monkeypatch.setattr(app, "HotkeyListener", FakeKeys)
    monkeypatch.setattr(FakeKeys, "script", ())
    app.run_hands_free(session, CONFIG, world.cancel)
    assert world.acted == [("hotkey", ("media_volume_mute",))]
    assert [line for line in shown if line.startswith("You:")] == [
        "You:    Ultron, mute",
        "You:    Ultron, goodbye",
    ]
    assert speaker.said == ["Goodbye."]


def test_quiet_recordings_are_pointed_out(tmp_path: Path) -> None:
    session, _speaker, shown = _session(World(), "", tmp_path)
    session.on_clip(np.zeros(16000, dtype=np.int16), mic_ms=120.0)
    assert "very quiet" in shown[-1]
    record = json.loads((tmp_path / "latency.jsonl").read_text(encoding="utf-8"))
    assert (record["mic_ms"], record["audio_s"], record["level"]) == (120.0, 1.0, 0.0)


@pytest.mark.skipif(sys.platform != "win32", reason="needs the Windows key list")
def test_a_misspelled_talk_key_is_an_error(tmp_path: Path) -> None:
    session, _speaker, _shown = _session(World(), "", tmp_path)
    config = replace(CONFIG, audio=replace(CONFIG.audio, ptt_key="f88"))
    with pytest.raises(ConfigError, match="f88"):
        app.run_push_to_talk(session, config, threading.Event())


@pytest.mark.parametrize(
    "answer",
    ["yes", "Yes please close it.", "ya", "close it", "Close this window.", "okay do it"],
)
def test_many_ways_to_say_yes(answer: str) -> None:
    world = World(titles=["Notes"], processes=["notepad.exe"])
    world.assistant.handle("close this window")
    assert world.assistant.handle(answer).status == "done"
    assert world.acted == [("window", ("close",))]


def test_a_misheard_yes_does_not_lose_the_question() -> None:
    """From the live test: "yes" was heard as "Thank you." and then as "He is."."""
    world = World(titles=["Notes"], processes=["notepad.exe"])
    world.assistant.handle("close this window")
    for heard in ("Thank you.", "He is."):
        reply = world.assistant.handle(heard)
        assert reply.text == "Sorry, I didn't catch that. Should I close this window?"
        assert world.acted == []
    assert world.assistant.handle("Yes.").status == "done"


def test_the_question_is_repeated_only_twice() -> None:
    world = World(titles=["Notes"], processes=["notepad.exe"])
    world.assistant.handle("close this window")
    for _ in range(3):
        last = world.assistant.handle("blah blah")
    assert last.status == "unknown"
    world.assistant.handle("yes")
    assert world.acted == []


def _speak(world: World, tmp_path: Path, first: str, second: str, *, ambient: bool = False
           ) -> tuple[str | None, list[str]]:
    session, _speaker, shown = _session(world, first, tmp_path, again=second)
    reply = session.on_clip(np.ones(16000, dtype=np.int16), ambient=ambient)
    return (reply.status if reply else None), shown


def test_second_listen_rescues_a_command(tmp_path: Path) -> None:
    status, shown = _speak(World(), tmp_path, "Smoot!", "Mute")
    assert status == "done"
    assert shown[0] == "You:    Mute  (first heard: Smoot!)"


def test_second_listen_asks_before_anything_risky(tmp_path: Path) -> None:
    world = World(titles=["Page"], processes=["brave.exe"])
    status, _shown = _speak(world, tmp_path, "Close this step.", "Close this tab.")
    assert (status, world.acted) == ("ask", [])


def test_second_listen_is_ignored_if_it_makes_no_sense_either(tmp_path: Path) -> None:
    status, shown = _speak(World(), tmp_path, "blah blah", "Open Open Open")
    assert (status, shown[0]) == ("unknown", "You:    blah blah")


def test_second_listen_never_answers_a_question(tmp_path: Path) -> None:
    """Expecting certain words could turn noise into a "yes"."""
    world = World(titles=["Notes"], processes=["notepad.exe"])
    world.assistant.handle("close this window")
    status, _shown = _speak(world, tmp_path, "He is.", "Yes")
    assert (status, world.acted) == ("ask", [])


def test_second_listen_cannot_wake_ultron(tmp_path: Path) -> None:
    world = World()
    status, shown = _speak(world, tmp_path, "blah blah", "Ultron, mute", ambient=True)
    assert (status, shown, world.acted) == (None, [], [])
    status, _shown = _speak(world, tmp_path, "Ultron, smoot", "Ultron, mute", ambient=True)
    assert status == "done"
