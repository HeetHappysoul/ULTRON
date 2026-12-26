import json
import zlib
from pathlib import Path

import numpy as np
import pytest

from ultron import app
from ultron.apps import AppCatalog, InstalledApp
from ultron.config import load_config
from ultron.meaning import CLOSE, OPEN, TALK_EXAMPLES, MeaningMatcher, load_embedder
from ultron.understand import Understander, meaning_phrases

ROOT = Path(__file__).resolve().parents[1]
CONFIG = load_config(ROOT / "config.toml")
CATALOG = AppCatalog([InstalledApp("Obsidian", "md.obsidian"), InstalledApp("Paint", "p!App")])


def _words_only(text: str) -> list[float]:
    """Stands in for the model: sentences that share words are close."""
    vector = np.zeros(4096)
    for word in text.split():
        vector[zlib.crc32(word.encode()) % 4096] += 1.0
    return vector.tolist()


@pytest.fixture(scope="module")
def ultron() -> Understander:
    matcher = MeaningMatcher(_words_only, meaning_phrases())
    return Understander.from_config(CONFIG, CATALOG, matcher)


@pytest.mark.parametrize(
    ("said", "action"),
    [
        ("make obsidian go away", {"action": "close_app", "app": "Obsidian"}),
        ("i am done with brave", {"action": "close_app", "app": "brave"}),
        ("get rid of brave", {"action": "close_app", "app": "brave"}),
        ("i want to use paint", {"action": "open_app", "app": "Paint"}),
    ],
)
def test_meaning_finds_the_app_and_asks(
    ultron: Understander, said: str, action: dict[str, str]
) -> None:
    meant = ultron.understand(said)
    assert (meant.status, [a.to_dict() for a in meant.actions]) == ("ask", [action])


@pytest.mark.parametrize(
    "said",
    [
        "i am not done with brave",
        "never make obsidian go away",
        "dont make obsidian go away",
        "i am done with brave, forget it",
        "delete brave and make the app go away",
        "i am done with brave and obsidian",
        "turn off the lights",
        "whats the weather",
        "she opened paint last night",
        "my brother uses brave every day",
    ],
)
def test_meaning_is_not_used_for_these(ultron: Understander, said: str) -> None:
    assert ultron.understand(said).actions == ()


def test_closing_a_website_by_meaning_explains_tabs(ultron: Understander) -> None:
    assert ultron.understand("i am done with github").status == "close_site"


def test_two_steps_may_mix_a_phrase_and_a_meaning(ultron: Understander) -> None:
    meant = ultron.understand("make obsidian go away and open notepad")
    assert meant.status == "ask"
    assert [str(a.kind) for a in meant.actions] == ["close_app", "open_app"]


def test_misheard_app_names_keep_the_spelling_match(ultron: Understander) -> None:
    assert ultron.understand("close obsidean").actions[0].args["app"] == "Obsidian"


def test_risky_phrases_are_not_reachable_by_meaning() -> None:
    kinds = {json.loads(label)["action"] for label, _text in meaning_phrases()}
    commands = {json.loads(label).get("command") for label, _text in meaning_phrases()}
    assert "exit" not in kinds
    assert "enter" not in commands


def test_named_examples_need_a_name() -> None:
    matcher = MeaningMatcher(_words_only, meaning_phrases())
    assert matcher.match("close the app", named=True).label == CLOSE
    assert matcher.match("launch the app", named=True).label == OPEN
    assert matcher.match("launch the app", named=False).label not in (OPEN, CLOSE)
    assert matcher.match(TALK_EXAMPLES[0], named=False).talk == pytest.approx(1.0, abs=1e-5)


def test_examples_are_saved_and_rebuilt_when_damaged(tmp_path: Path) -> None:
    calls: list[str] = []

    def _embed(text: str) -> list[float]:
        calls.append(text)
        return _words_only(text)

    cache = tmp_path / "examples.npz"
    MeaningMatcher(_embed, meaning_phrases(), cache)
    built = len(calls)
    MeaningMatcher(_embed, meaning_phrases(), cache)
    assert len(calls) == built
    MeaningMatcher(_embed, [("{}", "a new phrase")], cache)
    assert len(calls) > built
    cache.write_bytes(b"broken")
    assert MeaningMatcher(_embed, meaning_phrases(), cache).match("mute", named=False)


def test_missing_model_is_not_an_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert load_embedder(CONFIG.stt, tmp_path) is None
    monkeypatch.chdir(tmp_path)
    assert app.load_meaning(CONFIG) is None
    assert "--get-model" in capsys.readouterr().out


def test_half_of_a_sentence_is_never_the_whole_answer(ultron: Understander) -> None:
    both = ultron.understand("make obsidian go away and how much battery is left")
    assert [str(a.kind) for a in both.actions] == ["close_app", "tell"]
    unclear = ultron.understand("water the plants and how much battery is left")
    assert unclear.actions == ()
    one_wish = ultron.understand("i am done with brave. get rid of it.")
    assert [a.to_dict() for a in one_wish.actions] == [{"action": "close_app", "app": "brave"}]
