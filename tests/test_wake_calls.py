from pathlib import Path

import numpy as np
import pytest

from test_assistant import World, _segments, _session, _tone
from ultron.wake import CALLED, hidden_calls, last_words


@pytest.mark.parametrize(
    "heard",
    [
        "What a day. Ultron, mute",
        "Next song: Ultron mute",
        "I'll run mute",
        "Open Brave I'll run mute",
        "All trong, mute",
        "I'll try on mute",
    ],
)
def test_the_name_is_found_when_late_or_misheard(heard: str) -> None:
    world = World()
    reply = world.assistant.handle_ambient(heard)
    assert reply is not None
    assert world.acted == [("hotkey", ("media_volume_mute",))]
    assert world.assistant.meant_for_me.lower() == "mute"


@pytest.mark.parametrize(
    "heard",
    [
        "please mute",
        "can you open Chrome",
        "she told me to open Notepad",
        "let me close this tab",
        "and then take a screenshot",
        "We watched the Ultron movie last night",
        "I'll run to the shop",
        "I'll train for the race",
        "mute",
    ],
)
def test_commands_without_the_name_are_ignored(heard: str) -> None:
    world = World(titles=["Page"], processes=["brave.exe"])
    assert world.assistant.handle_ambient(heard) is None
    assert world.acted == []


def test_a_misheard_name_asks_before_anything_risky() -> None:
    world = World(titles=["Page"], processes=["brave.exe"])
    reply = world.assistant.handle_ambient("I'll run close this tab")
    assert reply is not None
    assert (reply.status, world.acted) == ("ask", [])


def test_hidden_calls_put_the_surest_first() -> None:
    calls = hidden_calls("I'll run open Paint Ultron open Brave")
    assert calls[0] == (1.0, "open Brave")
    assert calls[1][0] >= CALLED


def test_talk_before_the_name_is_not_shown(tmp_path: Path) -> None:
    session, _speaker, shown = _session(World(), "My secret plan. Ultron, mute", tmp_path)
    session.on_clip(np.ones(16000, dtype=np.int16), ambient=True)
    assert shown[0] == "You:    Ultron, mute"
    assert "secret" not in " ".join(shown)


def _words(count: int, gap_ms: int) -> np.ndarray:
    parts = [part for _ in range(count) for part in (_tone(300, 0.1), _tone(gap_ms, 0.001))]
    return np.concatenate(parts)


def test_long_talk_does_not_make_it_deaf() -> None:
    """14 seconds without a real pause, then a command."""
    quiet = _tone(1500, 0.001)
    lengths = _segments(np.concatenate([quiet, _words(35, 100), quiet, _tone(1000, 0.1), quiet]))
    assert max(lengths) <= 12.1
    assert 1.0 < lengths[-1] < 2.2


def test_last_words_start_after_a_pause() -> None:
    clip = np.concatenate([_tone(6000, 0.1), _tone(300, 0.001), _tone(1500, 0.1)])
    ending = last_words(clip)
    assert ending is not None
    assert 1.4 < len(ending) / 16000 < 1.8
    assert last_words(_tone(3000, 0.1)) is None
    assert last_words(np.empty(0, dtype=np.int16)) is None
