"""Mutes the PC's sound while the user talks, so music never reaches the microphone.

The sound must always come back. It is restored on every way out of a recording, and the
PC stays muted afterwards only if the user had muted it before.
"""

import atexit
import contextlib
import ctypes
import sys
import threading
import uuid
from collections.abc import Callable
from typing import Any, Protocol


class Output(Protocol):
    """One speaker or headphone."""

    def muted(self) -> bool: ...

    def mute(self, on: bool) -> None: ...

    def close(self) -> None: ...


class Quiet:
    """Mutes the sound for a moment and brings back what was there before."""

    def __init__(self, find_output: Callable[[], Output] | None = None) -> None:
        self._find_output = find_output or DefaultOutput
        self._lock = threading.Lock()
        self._output: Output | None = None  # Set only while Ultron itself has muted it.
        self._told = False
        atexit.register(self.restore)

    def hush(self) -> None:
        """Mute, unless it is muted already. Never stops a recording if that fails."""
        with self._lock:
            if self._output is not None:
                return
            try:
                output = self._find_output()
                if output.muted():
                    output.close()
                    return  # The user muted it, so it must stay muted afterwards.
                self._output = output
                output.mute(True)
            except Exception as exc:  # noqa: BLE001 - e.g. no speaker is connected
                self._tell(f"The PC's sound could not be muted: {exc}")

    def restore(self) -> None:
        """Bring the sound back, on the same speaker, if Ultron muted it."""
        with self._lock:
            output, self._output = self._output, None
            if output is None:
                return
            try:
                output.mute(False)
                output.close()
            except Exception as exc:  # noqa: BLE001 - e.g. headphones were unplugged
                self._told = False
                self._tell(f"If the PC is still muted, press its mute key. ({exc})")

    def _tell(self, text: str) -> None:
        if not self._told:
            self._told = True
            print(text, file=sys.stderr)


def restore_if_closed(quiet: Quiet) -> Any:
    """Also bring the sound back when the terminal window is closed (Windows only).

    Windows ends a program then without its normal clean-up. Keep the returned object.
    """
    kind = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_ulong)

    def _closing(event: int) -> int:
        if event >= 2:  # Window closed, signed out or shut down. Not Ctrl+C.
            quiet.restore()
        return 0  # Windows carries on as usual.

    handler = kind(_closing)
    ctypes.windll.kernel32.SetConsoleCtrlHandler(handler, 1)
    return handler


_ENUMERATOR = "BCDE0395-E52F-467C-8E3D-C4579291692E"
_I_ENUMERATOR = "A95664D2-9614-4F35-A746-DE8DB63617E6"
_I_VOLUME = "5CDF2C82-841E-4546-9722-0CF74078229A"  # IAudioEndpointVolume
_ANY_SERVER = 23  # CLSCTX_ALL
_SOUND_OUT, _MULTIMEDIA = 0, 1
# Places of the functions in each Windows interface. The first three are always the same.
_RELEASE, _DEFAULT_DEVICE, _ACTIVATE, _SET_MUTE, _GET_MUTE = 2, 4, 3, 14, 15


def _guid(text: str) -> Any:
    return (ctypes.c_byte * 16).from_buffer_copy(uuid.UUID(text).bytes_le)


def _call(thing: Any, place: int, types: tuple[Any, ...], *values: Any) -> None:
    """Call one function of a Windows object. Raises OSError if Windows refuses."""
    table = ctypes.cast(thing, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    kind = ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, *types)
    kind(table[place])(thing, *values)


def _release(thing: Any) -> None:
    if thing:
        table = ctypes.cast(thing, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))
        kind = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)
        kind(table.contents[_RELEASE])(thing)


def _join_com(ole: Any) -> None:
    """Each thread must join once. Joining again, or in another style, is harmless."""
    with contextlib.suppress(OSError):
        ole.CoInitializeEx(None, 0)


class DefaultOutput:
    """The speaker or headphone Windows plays through right now."""

    def __init__(self) -> None:
        self._ole = ctypes.OleDLL("ole32")
        _join_com(self._ole)
        pointer, number = ctypes.c_void_p, ctypes.c_int
        finder, device, self._volume = pointer(), pointer(), pointer()
        try:
            self._ole.CoCreateInstance(
                _guid(_ENUMERATOR),
                None,
                _ANY_SERVER,
                _guid(_I_ENUMERATOR),
                ctypes.byref(finder),
            )
            _call(
                finder,
                _DEFAULT_DEVICE,
                (number, number, pointer),
                _SOUND_OUT,
                _MULTIMEDIA,
                ctypes.byref(device),
            )
            _call(
                device,
                _ACTIVATE,
                (pointer, ctypes.c_ulong, pointer, pointer),
                _guid(_I_VOLUME),
                _ANY_SERVER,
                None,
                ctypes.byref(self._volume),
            )
        finally:
            _release(device)
            _release(finder)

    def muted(self) -> bool:
        """True if this speaker is muted."""
        _join_com(self._ole)
        answer = ctypes.c_int()
        _call(self._volume, _GET_MUTE, (ctypes.c_void_p,), ctypes.byref(answer))
        return bool(answer.value)

    def mute(self, on: bool) -> None:
        """Mute or unmute this speaker."""
        _join_com(self._ole)
        _call(self._volume, _SET_MUTE, (ctypes.c_int, ctypes.c_void_p), int(on), None)

    def close(self) -> None:
        """Let go of the speaker."""
        _release(self._volume)
        self._volume = None
