"""Countdown timers. They only need a clock, so tests never have to wait."""

import time
from collections.abc import Callable
from dataclasses import dataclass

MAX_TIMERS = 10


@dataclass(frozen=True)
class Timer:
    """One running countdown."""

    seconds: int
    label: str
    ends_at: float


class TimerBoard:
    """Holds running timers. The main loop asks it which ones have finished."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._timers: list[Timer] = []

    def add(self, seconds: int, label: str = "") -> bool:
        """Start a timer, or return False when too many are running."""
        if len(self._timers) >= MAX_TIMERS:
            return False
        self._timers.append(Timer(seconds, label, self._clock() + seconds))
        self._timers.sort(key=lambda timer: timer.ends_at)
        return True

    def remaining(self) -> list[tuple[Timer, float]]:
        """Running timers with seconds left, soonest first."""
        now = self._clock()
        return [(timer, max(0.0, timer.ends_at - now)) for timer in self._timers]

    def pop_finished(self) -> list[Timer]:
        """Remove and return every timer that has finished."""
        now = self._clock()
        finished = [timer for timer in self._timers if timer.ends_at <= now]
        self._timers = [timer for timer in self._timers if timer.ends_at > now]
        return finished

    def clear(self) -> int:
        """Cancel every timer and return how many there were."""
        count = len(self._timers)
        self._timers.clear()
        return count
