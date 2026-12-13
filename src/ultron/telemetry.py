import json
import logging
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

_VALID_LOG_LEVELS = frozenset({"DEBUG", "INFO", "WARNING", "ERROR"})
_LOG_FORMAT = "%(asctime)s | %(levelname)s | %(name)s | %(message)s"


def setup_logging(level: str) -> None:
    """Configure root standard logging with a timestamped format."""
    if not isinstance(level, str) or level not in _VALID_LOG_LEVELS:
        raise ValueError(f"Invalid log level: {level!r}")

    numeric_level = getattr(logging, level)
    root = logging.getLogger()
    root.setLevel(numeric_level)

    if not any(type(handler) is logging.StreamHandler for handler in root.handlers):
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter(_LOG_FORMAT))
        root.addHandler(handler)


class LatencyTracker:
    """Per-command stage and total latency tracker."""

    def __init__(self, clock: Callable[[], int] = time.perf_counter_ns) -> None:
        self.command_id: str = uuid.uuid4().hex
        self._clock: Callable[[], int] = clock
        self._start_ns: int = self._clock()
        self.stages: dict[str, float] = {}

    @contextmanager
    def stage(self, name: str) -> Iterator[None]:
        """Measure elapsed milliseconds for a named stage."""
        start_ns = self._clock()
        try:
            yield
        finally:
            elapsed_ns = self._clock() - start_ns
            self.stages[f"{name}_ms"] = round(elapsed_ns / 1_000_000, 2)

    def finish(self) -> dict[str, Any]:
        """Return the finalized latency record for this command."""
        total_ms = round((self._clock() - self._start_ns) / 1_000_000, 2)
        record: dict[str, Any] = {
            "ts": datetime.now(UTC).isoformat(),
            "command_id": self.command_id,
        }
        record.update(self.stages)
        record["total_ms"] = total_ms
        return record


class LatencyLogger:
    """Thread-safe JSON-lines logger for latency records."""

    def __init__(self, log_dir: Path | str, filename: str) -> None:
        self._log_dir = Path(log_dir)
        self._log_dir.mkdir(parents=True, exist_ok=True)
        self.path = self._log_dir / filename
        self._lock = threading.Lock()

    def log(self, record: dict[str, Any]) -> None:
        """Append a single JSON record line safely."""
        line = json.dumps(record) + "\n"
        with self._lock:
            self._log_dir.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as handle:
                handle.write(line)
