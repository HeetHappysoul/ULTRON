import json
import logging
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

import pytest

from ultron.telemetry import LatencyLogger, LatencyTracker, setup_logging


class _FakeClock:
    def __init__(self, ticks_ns: list[int]) -> None:
        self._ticks = iter(ticks_ns)

    def __call__(self) -> int:
        return next(self._ticks)


def test_setup_logging_configures_level_and_timestamped_handler() -> None:
    root = logging.getLogger()
    old_level = root.level
    old_handlers = list(root.handlers)
    try:
        setup_logging("WARNING")
        assert root.level == logging.WARNING
        stream_handlers = [h for h in root.handlers if type(h) is logging.StreamHandler]
        assert len(stream_handlers) == 1
        formatter = stream_handlers[0].formatter
        assert formatter is not None
        assert "%(asctime)s" in (formatter._fmt or "")

        setup_logging("DEBUG")
        assert root.level == logging.DEBUG
        stream_handlers = [h for h in root.handlers if type(h) is logging.StreamHandler]
        assert len(stream_handlers) == 1
    finally:
        root.setLevel(old_level)
        root.handlers[:] = old_handlers


@pytest.mark.parametrize("bad_level", ["TRACE", "info", "CRITICAL"])
def test_setup_logging_invalid_level_raises(bad_level: str) -> None:
    with pytest.raises(ValueError, match="Invalid log level"):
        setup_logging(bad_level)


def test_latency_tracker_exact_stages_and_total_with_fake_clock() -> None:
    # creation=0, stt_start=5ms, stt_end=17.345ms, llm_start=20ms, llm_end=70.5ms, finish=75.126ms
    clock = _FakeClock(
        [
            0,
            5_000_000,
            17_345_000,
            20_000_000,
            70_500_000,
            75_126_000,
        ]
    )
    tracker = LatencyTracker(clock=clock)
    parsed_uuid = uuid.UUID(hex=tracker.command_id)
    assert parsed_uuid.version == 4
    assert tracker.command_id == parsed_uuid.hex

    with tracker.stage("stt"):
        pass
    with tracker.stage("llm"):
        pass

    record = tracker.finish()
    assert record["command_id"] == tracker.command_id
    assert record["stt_ms"] == 12.35
    assert isinstance(record["stt_ms"], float)
    assert record["llm_ms"] == 50.5
    assert record["total_ms"] == 75.13

    parsed_ts = datetime.fromisoformat(record["ts"])
    assert parsed_ts.tzinfo == UTC


def test_latency_tracker_records_stage_on_exception() -> None:
    clock = _FakeClock([1_000_000, 2_000_000, 16_250_000, 20_000_000])
    tracker = LatencyTracker(clock=clock)

    with pytest.raises(RuntimeError, match="boom"), tracker.stage("tts"):
        raise RuntimeError("boom")

    assert tracker.stages["tts_ms"] == 14.25
    record = tracker.finish()
    assert record["tts_ms"] == 14.25
    assert record["total_ms"] == 19.0


def test_latency_logger_creates_dir_and_appends_across_instances(tmp_path: Path) -> None:
    log_dir = tmp_path / "nested" / "logs"
    assert not log_dir.exists()

    logger_a = LatencyLogger(log_dir, "latency.jsonl")
    assert log_dir.is_dir()
    logger_a.log({"command_id": "a", "total_ms": 1.5})

    logger_b = LatencyLogger(log_dir, "latency.jsonl")
    logger_b.log({"command_id": "b", "total_ms": 2.5})

    lines = (log_dir / "latency.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    assert json.loads(lines[0]) == {"command_id": "a", "total_ms": 1.5}
    assert json.loads(lines[1]) == {"command_id": "b", "total_ms": 2.5}


def test_latency_logger_thread_safety(tmp_path: Path) -> None:
    logger = LatencyLogger(tmp_path / "logs", "latency.jsonl")
    barrier = threading.Barrier(10)

    def worker(thread_idx: int) -> None:
        barrier.wait()
        for item_idx in range(50):
            logger.log({"thread": thread_idx, "seq": item_idx})

    with ThreadPoolExecutor(max_workers=10) as executor:
        futures = [executor.submit(worker, i) for i in range(10)]
        for future in futures:
            future.result()

    lines = (tmp_path / "logs" / "latency.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 500
    parsed = [json.loads(line) for line in lines]
    assert {(entry["thread"], entry["seq"]) for entry in parsed} == {
        (t, s) for t in range(10) for s in range(50)
    }
