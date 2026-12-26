"""Spoken replies through the voices already built into Windows (no download)."""

import queue
import sys
import threading
from typing import Any, Protocol

_ASYNC = 1  # SVSFlagsAsync
_PURGE = 2  # SVSFPurgeBeforeSpeak
_NOT_XML = 16  # SVSFIsNotXML: read "<" aloud instead of treating it as markup
_POLL_MS = 50


class Speaker(Protocol):
    """Says text aloud without blocking the caller."""

    @property
    def busy(self) -> bool: ...

    def say(self, text: str) -> None: ...

    def stop(self) -> None: ...

    def close(self, timeout: float = 10.0) -> None: ...


class SilentSpeaker:
    """Used when voice replies are off. Replies are still printed."""

    busy = False

    def say(self, text: str) -> None:
        """Do nothing."""

    def stop(self) -> None:
        """Do nothing."""

    def close(self, timeout: float = 10.0) -> None:
        """Do nothing."""


def _create_sapi_voice() -> Any:
    import win32com.client

    return win32com.client.Dispatch("SAPI.SpVoice")


class SapiSpeaker:
    """Speaks on its own thread, so talking never delays listening.

    Windows ties a voice to the thread that made it, so the voice is created and
    used only inside that thread.
    """

    def __init__(
        self, voice: str = "default", rate: int = 0, voice_factory: Any = None
    ) -> None:
        self._voice_name = voice
        self._rate = rate
        self._factory = voice_factory or _create_sapi_voice
        self._queue: queue.Queue[str | None] = queue.Queue()
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._waiting = 0
        self.error: Exception | None = None
        self._ready = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def wait_ready(self, timeout: float = 5.0) -> bool:
        """Wait for the voice to load. False means replies will only be printed."""
        return self._ready.wait(timeout) and self.error is None

    @property
    def busy(self) -> bool:
        """True while something is being said or is waiting to be said."""
        with self._lock:
            return self._waiting > 0

    def say(self, text: str) -> None:
        """Queue text to be spoken."""
        if not text or self.error is not None:
            return
        with self._lock:
            self._stop.clear()
            self._waiting += 1
        self._queue.put(text)

    def stop(self) -> None:
        """Go quiet at once and forget anything still waiting."""
        with self._lock:
            self._stop.set()

    def close(self, timeout: float = 10.0) -> None:
        """Finish what is being said, then end the thread."""
        self._queue.put(None)
        self._thread.join(timeout)

    def _run(self) -> None:
        com: Any = None
        try:
            if sys.platform == "win32":
                import pythoncom

                com = pythoncom
                com.CoInitialize()
            voice = self._factory()
            voice.Rate = self._rate
            self._pick_voice(voice)
        except Exception as exc:  # noqa: BLE001 - no voice must not stop the assistant
            self.error = exc
            with self._lock:
                self._waiting = 0
            self._ready.set()
            return
        self._ready.set()
        while (text := self._queue.get()) is not None:
            try:
                if not self._stop.is_set():
                    self._speak(voice, text)
            except Exception as exc:  # noqa: BLE001 - e.g. headphones unplugged mid-word
                print(f"Voice error: {exc}", file=sys.stderr)
            finally:
                with self._lock:
                    self._waiting = max(0, self._waiting - 1)
        del voice
        if com is not None:
            com.CoUninitialize()

    def _speak(self, voice: Any, text: str) -> None:
        voice.Speak(text, _ASYNC | _NOT_XML)
        while not voice.WaitUntilDone(_POLL_MS):
            if self._stop.is_set():
                voice.Speak("", _ASYNC | _PURGE)
                return

    def _pick_voice(self, voice: Any) -> None:
        if self._voice_name.strip().lower() == "default":
            return
        voices = voice.GetVoices()
        names = []
        for index in range(voices.Count):
            token = voices.Item(index)
            names.append(token.GetDescription())
            if self._voice_name.lower() in names[-1].lower():
                voice.Voice = token
                return
        print(
            f"Voice {self._voice_name!r} not found, using the default. "
            f"Installed: {', '.join(names)}",
            file=sys.stderr,
        )
