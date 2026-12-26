"""Run Ultron: python -m ultron [--live] [--hands-free | --text] [--quiet]."""

import argparse
import queue
import sys
import threading
import time
from collections.abc import Callable, Sequence
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
from numpy.typing import NDArray

from ultron.actions import Action, ActionType
from ultron.apps import load_catalog
from ultron.assistant import Assistant, Reply, describe, key_terms, second_terms
from ultron.audio import MicSource, PTTWorker, PushToTalk
from ultron.bar import (
    LISTENING,
    THINKING,
    Bar,
    BarView,
    NoBar,
    VoiceBar,
    view_for,
    working_on,
)
from ultron.config import Config, ConfigError, load_config
from ultron.executor import Executor, OSBackend, _DryRunOnlyBackend
from ultron.hotkeys import HotkeyListener, is_known_key
from ultron.meaning import MeaningMatcher, cache_path, download_model, load_embedder
from ultron.quiet import Quiet, restore_if_closed
from ultron.speech import SapiSpeaker, SilentSpeaker, Speaker
from ultron.stt import MoonshineSTT, STTEngine, STTError
from ultron.telemetry import LatencyLogger, LatencyTracker
from ultron.understand import meaning_phrases
from ultron.wake import MicStream, Segmenter, last_words, loudness
from ultron.win_backend import WindowsBackend

_POLL_S = 0.05
_ECHO_TAIL_S = 0.3
# Silence before a clip changes how the model hears "Ultron", so try two amounts.
_NAME_LEADS_S = (0.6, 0.3)
_SCREENSHOT_S = 0.8  # Windows takes the picture a moment after the keys are pressed.
_CANCELLED = view_for("cancelled", "Cancelled.")
_QUIET_LEVEL = 0.006  # Below this, a recording is close to silence.


class Session:
    """Connects speech-to-text, the conversation and the spoken reply."""

    def __init__(
        self,
        assistant: Assistant,
        speaker: Speaker,
        *,
        stt: STTEngine | None = None,
        latency: LatencyLogger | None = None,
        idle_timeout_s: float = 3600.0,
        clock: Callable[[], float] = time.monotonic,
        out: Callable[[str], None] | None = None,
        bar: Bar | None = None,
    ) -> None:
        self.bar: Bar = bar or NoBar()
        self.assistant = assistant
        self.speaker = speaker
        self._stt = stt
        self._latency = latency
        self._idle_timeout_s = idle_timeout_s
        self._clock = clock
        self._out = out or (lambda line: print(line, flush=True))
        self._last_active = clock()
        self.ended = False

    def on_clip(
        self, clip: NDArray[np.int16], *, ambient: bool = False, mic_ms: float = 0.0
    ) -> Reply | None:
        """Transcribe one recording, act on it and reply."""
        if self._stt is None:
            raise STTError("no speech-to-text engine")
        if not ambient:
            self.bar.show(THINKING)  # Hands-free: nothing shows until it is called.
        tracker = LatencyTracker()
        with tracker.stage("stt"):
            heard = self._stt.transcribe(clip).text
            again = ""
            if not self.assistant.makes_sense(heard, ambient=ambient):
                again = self._second_try(clip, heard, ambient=ambient)
        with tracker.stage("act"):
            reply = (
                self.assistant.handle_ambient(again or heard, unsure=bool(again))
                if ambient
                else self.assistant.handle(again or heard, unsure=bool(again))
            )
        if reply is None:
            return None  # Not for Ultron: not shown, not logged.
        record = tracker.finish()
        record["status"] = reply.status  # Timings only. Never the words spoken.
        level = loudness(clip)
        record["mic_ms"] = round(mic_ms, 1)
        record["audio_s"] = round(len(clip) / 16000, 2)
        record["level"] = round(level, 4)
        if self._latency is not None:
            self._latency.log(record)
        note = f"  (first heard: {heard or 'nothing'})" if again and not ambient else ""
        said = again or heard
        if ambient and self.assistant.meant_for_me != said:
            said = f"Ultron, {self.assistant.meant_for_me}"  # Not the talk before it.
        self._out(f"You:    {said or '(nothing)'}{note}")
        self.bar.show(view_for(reply.status, reply.text, said))
        self._deliver(reply, f"  [{record['total_ms']:.0f} ms]")
        if level < _QUIET_LEVEL and not ambient:
            self._out("        (That recording was very quiet. Is the right mic on?)")
        return reply

    def _second_try(self, clip: NDArray[np.int16], heard: str, *, ambient: bool) -> str:
        """Listen to the same recording again. Returns '' if that did not help."""
        if self._stt is None:
            return ""
        tries = [(clip, 0.0)]
        if ambient:
            tries = [(clip, lead_s) for lead_s in _NAME_LEADS_S]
            ending = last_words(clip)
            if ending is not None:
                tries.insert(0, (ending, _NAME_LEADS_S[0]))
        for part, lead_s in tries:
            again = self._stt.listen_again(part, lead_s=lead_s).text
            if again == heard or not self.assistant.makes_sense(again, ambient=ambient):
                continue
            if not ambient or self.assistant.is_called(again):
                return again
        return ""

    def on_text(self, text: str) -> Reply:
        """Handle one typed command."""
        reply = self.assistant.handle(text)
        self._deliver(reply)
        return reply

    def tick(self) -> None:
        """Announce finished timers and end the session after a long silence."""
        for text in self.assistant.announcements():
            self._last_active = self._clock()
            self._out(f"Ultron: {text}")
            self.bar.show(BarView("question", text, "Timer", 10.0))
            self.speaker.say(text)
        if self.assistant.timers.remaining():
            self._last_active = self._clock()
        elif self._clock() - self._last_active >= self._idle_timeout_s:
            self._out("Ultron: Nothing for a while, so I'm switching off.")
            self.ended = True

    def _deliver(self, reply: Reply, note: str = "") -> None:
        self._last_active = self._clock()
        self._out(f"Ultron: {reply.text}{note}")
        if reply.speak:
            self.speaker.say(reply.text)
        if reply.end:
            self.ended = True


def run_push_to_talk(
    session: Session,
    config: Config,
    cancel: threading.Event,
    quiet: Quiet | None = None,
) -> None:
    """Hold the key, speak, let go. Esc stops speech, typing and recording."""
    if not is_known_key(config.audio.ptt_key):
        raise ConfigError(f"[audio].ptt_key is not a key: {config.audio.ptt_key!r}")
    clips: queue.Queue[NDArray[np.int16]] = queue.Queue()
    events: queue.Queue[str | None] = queue.Queue()

    talking = threading.Event()

    def _on_press() -> None:
        cancel.clear()
        talking.set()
        session.speaker.stop()  # Ultron must not hear itself.

    def _on_error(exc: Exception) -> None:
        print(f"Microphone problem: {exc}", file=sys.stderr)
        session.bar.show(BarView("problem", "I can't use the microphone.", "Check Windows' sound settings"))

    # The recorder has its own cancel flag. Sharing one let the worker clear an Esc
    # that was meant to stop a running action.
    source = MicSource(config.audio.sample_rate, config.audio.channels)
    source.prepare()
    _connect_level(session.bar, lambda: loudness(source.latest))
    ptt = PushToTalk(source, config.audio, quiet=quiet)
    worker = PTTWorker(
        ptt,
        events,
        on_clip=clips.put,
        ignore_idle_cancel=True,
        on_press=_on_press,
        on_error=_on_error,
        on_listening=lambda: session.bar.show(LISTENING),
        on_nothing=session.bar.hide,
        on_cancel=lambda: session.bar.show(_CANCELLED),
    )
    key = config.audio.ptt_key.upper()
    session.bar.show(BarView("done", f"Hold {key} and speak", "Ultron is ready"))
    print(f"Ready. Hold {key}, wait for the beep, then speak. Esc stops, Ctrl+C quits.")
    with (
        closing(source),
        worker,
        HotkeyListener(config.audio.ptt_key, events, cancel),
    ):
        while not session.ended:
            if cancel.is_set():
                session.speaker.stop()
                session.assistant.put_away()
            if talking.is_set():
                talking.clear()
                session.assistant.look_ahead()
            too_long = ptt.check_timeout()
            if too_long is not None:
                clips.put(too_long)
            try:
                clip = clips.get(timeout=_POLL_S)
            except queue.Empty:
                pass
            else:
                if cancel.is_set():
                    session.bar.show(_CANCELLED)
                else:
                    session.on_clip(clip, mic_ms=ptt.mic_ms)
            session.tick()


def run_hands_free(session: Session, config: Config, cancel: threading.Event) -> None:
    """Listen all the time and act only on speech that starts with "Ultron"."""
    segmenter = Segmenter(config.audio.sample_rate)
    keys: queue.Queue[str | None] = queue.Queue()
    print('Ready. Say "Ultron" and a command. Esc stops, Ctrl+C quits.')
    print("The microphone is on. Speech without my name is thrown away.")
    session.bar.show(BarView("done", "Say “Ultron” and a command", "Ultron is ready"))
    deaf_until = 0.0
    with (
        MicStream(config.audio.sample_rate, segmenter.frame_size) as mic,
        HotkeyListener(config.audio.ptt_key, keys, cancel),
    ):
        while not session.ended:
            if cancel.is_set():
                session.speaker.stop()
                session.assistant.put_away()
                cancel.clear()
            if session.speaker.busy:
                deaf_until = time.monotonic() + _ECHO_TAIL_S
            if time.monotonic() < deaf_until:
                mic.clear()
                segmenter.reset()
                time.sleep(_POLL_S)
            else:
                try:
                    clip = segmenter.feed(mic.frames.get(timeout=_POLL_S))
                except queue.Empty:
                    clip = None
                if clip is not None:
                    session.on_clip(clip, ambient=True)
            session.tick()


def run_text(session: Session) -> None:
    """Type commands instead of speaking them."""
    lines: queue.Queue[str | None] = queue.Queue()

    def _read() -> None:
        for line in sys.stdin:
            lines.put(line.strip())
        lines.put(None)

    threading.Thread(target=_read, daemon=True).start()
    print("Ready. Type a command and press Enter. Ctrl+C quits.", flush=True)
    while not session.ended:
        try:
            line = lines.get(timeout=_POLL_S)
        except queue.Empty:
            session.tick()
            continue
        if line is None:
            return
        if line:
            session.on_text(line)
        session.tick()


def show_control(bar: Bar, action: Action) -> None:
    """Show that Ultron is controlling the PC, right before it does."""
    if action.kind is ActionType.SCREENSHOT:
        bar.vanish(_SCREENSHOT_S)  # The picture is of the user's screen, not of Ultron.
    else:
        bar.show(working_on(describe(action)))


def _connect_level(bar: Bar, level: Callable[[], float]) -> None:
    """Let the bar move with the voice."""
    if isinstance(bar, VoiceBar):
        bar.level = level


def make_bar(config: Config, *, off: bool, live: bool) -> Bar:
    """Show the bar, or carry on without it if it is off or cannot open."""
    if off or not config.assistant.show_bar or sys.platform != "win32":
        return NoBar()
    bar = VoiceBar(badge="" if live else "Practice")
    if bar.wait_ready():
        return bar
    print(f"The on-screen bar is off: {bar.error}", file=sys.stderr)
    return NoBar()


def make_speaker(config: Config, *, quiet: bool) -> Speaker:
    """Use the Windows voice, or stay silent if it is off or cannot load."""
    if quiet or not config.assistant.voice_replies or sys.platform != "win32":
        return SilentSpeaker()
    speaker = SapiSpeaker(config.assistant.voice, config.assistant.voice_rate)
    if speaker.wait_ready():
        return speaker
    print(
        f"No voice available ({speaker.error}). Replies will be printed.",
        file=sys.stderr,
    )
    return SilentSpeaker()


def _load_stt(config: Config) -> STTEngine:
    if config.audio.sample_rate != 16000 or config.audio.channels != 1:
        raise STTError("[audio] must use sample_rate = 16000 and channels = 1")
    print("Loading the speech model...", flush=True)
    stt = MoonshineSTT(
        config.stt, key_terms=key_terms(config), second_terms=second_terms(config)
    )
    stt.load()
    return stt


def load_meaning(config: Config) -> MeaningMatcher | None:
    """Load the meaning model, or carry on without it if it is off or missing."""
    if not config.assistant.match_meaning:
        return None
    try:
        embed = load_embedder(config.stt)
        if embed is None:
            print("Meaning model not found. Add it with: python -m ultron --get-model")
            return None
        return MeaningMatcher(embed, meaning_phrases(), cache_path(config.stt))
    except Exception as exc:  # noqa: BLE001 - the fixed phrases still work without it
        print(f"Meaning model is off: {exc}", file=sys.stderr)
        return None


def _parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m ultron", description="Ultron, an offline voice assistant."
    )
    parser.add_argument(
        "--live",
        action="store_true",
        help="really do things. Without it, Ultron only says what it would do",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--hands-free", action="store_true", help='listen for "Ultron" instead of a key'
    )
    mode.add_argument("--text", action="store_true", help="type instead of speaking")
    mode.add_argument(
        "--get-model",
        action="store_true",
        help="download the model that matches meanings (about 200 MB), then exit",
    )
    parser.add_argument("--no-bar", action="store_true", help="hide the on-screen bar")
    parser.add_argument("--quiet", action="store_true", help="print replies only")
    parser.add_argument("--config", type=Path, default=Path("config.toml"))
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    """Start one assistant session."""
    args = _parse_args(argv)
    if sys.platform != "win32" and (args.live or not (args.text or args.get_model)):
        print("Error: off Windows, only --text without --live works.", file=sys.stderr)
        return 1
    speaker: Speaker = SilentSpeaker()
    bar: Bar = NoBar()
    stt: STTEngine | None = None
    quiet: Quiet | None = None
    try:
        config = load_config(args.config)
        if args.get_model:
            download_model(config.stt)
            print("Done. Ultron will use it from now on.")
            return 0
        config = replace(
            config, executor=replace(config.executor, dry_run=not args.live)
        )
        backend: OSBackend = WindowsBackend() if args.live else _DryRunOnlyBackend()
        cancel = threading.Event()
        catalog = load_catalog()
        executor = Executor(
            backend,
            config,
            cancel,
            catalog=catalog,
            on_control=lambda action: show_control(bar, action),
        )
        # One after the other: the speech library crashes if both load at the same time.
        assistant = Assistant(
            config, executor, catalog=catalog, meaning=load_meaning(config)
        )
        options: dict[str, Any] = {}
        if not args.text:
            stt = options["stt"] = _load_stt(config)
            options["latency"] = LatencyLogger(
                config.telemetry.log_dir, config.telemetry.latency_file
            )
        speaker = make_speaker(config, quiet=args.quiet)
        bar = make_bar(config, off=args.no_bar or args.text, live=args.live)
        if isinstance(bar, VoiceBar):
            executor.on_numbers = bar.numbers
        session = Session(
            assistant,
            speaker,
            idle_timeout_s=config.assistant.idle_timeout_min * 60,
            bar=bar,
            **options,
        )
        if args.live:
            print("LIVE: commands will really run on this PC.")
        else:
            print("PRACTICE MODE: nothing on this PC is touched. Add --live to act.")
        if args.text:
            run_text(session)
        elif args.hands_free:
            run_hands_free(session, config, cancel)
        else:
            # Practice mode leaves the PC alone, its sound included.
            if args.live and config.audio.mute_while_talking:
                quiet = Quiet()
                keep = restore_if_closed(quiet)  # noqa: F841 - Windows still calls it
            run_push_to_talk(session, config, cancel, quiet)
    except KeyboardInterrupt:
        speaker.stop()
        print("Stopped.", flush=True)
        return 130
    except (ConfigError, STTError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    finally:
        if quiet is not None:
            quiet.restore()
        speaker.close()
        bar.close()
        if isinstance(stt, MoonshineSTT):
            stt.close()
    return 0
