"""Match a sentence to a known command by meaning, with a small offline model.

EmbeddingGemma turns a sentence into a list of numbers, and sentences with a similar
meaning get similar numbers. The model writes nothing: it can only point at one of the
examples below, so it cannot invent a command.
"""

import hashlib
import json
import sys
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from numpy.typing import NDArray

from ultron.config import STTConfig

Embed = Callable[[str], Sequence[float]]

_MODEL = "embeddinggemma-300m"
_VARIANT = "q4"
_MODEL_FOLDER = Path("download.moonshine.ai/model") / _MODEL
_CACHE_FILE = "meaning_examples.npz"

OPEN = "open <app>"
CLOSE = "close <app>"
TALK = "talk"

# <app> stands for the name, so any installed app can use the same examples.
NAMED_EXAMPLES: dict[str, tuple[str, ...]] = {
    OPEN: (
        "open the app",
        "start the app",
        "launch the app",
        "bring up the app",
        "i want to use the app",
        "get the app running",
        "take me to the app",
        "can you put the app on",
        "let me see the app",
        "i need the app now",
    ),
    CLOSE: (
        "close the app",
        "quit the app",
        "exit the app",
        "get rid of the app",
        "i am done with the app",
        "shut the app",
        "stop running the app",
        "i dont need the app anymore",
        "make the app go away",
        "end the app",
    ),
}

# Ordinary sentences. If one of these is nearest, Ultron does nothing.
TALK_EXAMPLES: tuple[str, ...] = (
    "i went to the market yesterday",
    "she is coming home tomorrow",
    "the food was really good",
    "we should meet next week",
    "he told me a funny story",
    "it is very hot today",
    "my phone is old",
    "the train was late again",
    "i think the exam went well",
    "did you call your mother",
    "the match starts at seven",
    "that movie was too long",
    "i am so tired",
    "lets go for a walk",
    "the shop is closed on monday",
    "he opened the door for me",
    "she turned down the job offer",
    "they live in the next building",
    "i saved some money this month",
    "the window is broken",
    "he plays the guitar",
    "the song reminds me of school",
    "my computer is slow these days",
    "i will finish it later",
    "the meeting has moved to friday",
    "nobody answered the phone",
    "please pass the salt",
    "the battery in the clock is dead",
    "time flies so fast",
    "i copied the notes from my friend",
    "we need to talk about this",
    "the app store takes a big cut",
    "i read about that app in the news",
    "my friend made an app",
    "the app was in the news yesterday",
    "he closed the app shop yesterday",
    "she opened the app last night",
    "i used the app all day",
    "the app was very expensive",
    "my brother uses the app every day",
    "do you like the app",
    "the app is on the table",
    "i heard the app is good",
    # Requests Ultron cannot do. Without these, the nearest thing it can do would win.
    "turn off the lights",
    "turn on the fan",
    "what is the weather like",
    "whats the weather",
    "call my mother",
    "send him a message",
    "order some food",
    "book a cab",
    "read my emails to me",
    "make the screen brighter",
    "connect to the wifi",
    "set an alarm for the morning",
    "tell me a joke",
    "who won the match",
    "how do i cook rice",
    "translate this to hindi",
    "print this page",
    "shut down the laptop",
    "delete this file",
)


@dataclass(frozen=True)
class Meaning:
    """The nearest known example, and how it compares with the runners-up."""

    label: str
    example: str
    score: float
    rival: float  # best score of any other label
    talk: float  # best score of ordinary talk


def _unit(vectors: NDArray[np.float32]) -> NDArray[np.float32]:
    return vectors / np.maximum(np.linalg.norm(vectors, axis=-1, keepdims=True), 1e-9)


class MeaningMatcher:
    """Compares one sentence with every example."""

    def __init__(
        self,
        embed: Embed,
        phrases: Iterable[tuple[str, str]],
        cache: Path | None = None,
    ) -> None:
        self._embed = embed
        examples = [
            *phrases,
            *(
                (label, text)
                for label, texts in NAMED_EXAMPLES.items()
                for text in texts
            ),
            *((TALK, text) for text in TALK_EXAMPLES),
        ]
        self._labels = [label for label, _text in examples]
        self._texts = [text for _label, text in examples]
        self._vectors = self._load(cache)

    def _load(self, cache: Path | None) -> NDArray[np.float32]:
        """Work out the example numbers once and keep them for the next start."""
        key = hashlib.sha256(json.dumps([_VARIANT, self._texts]).encode()).hexdigest()
        if cache is not None and cache.is_file():
            try:
                with np.load(cache) as saved:
                    if str(saved["key"]) == key:
                        return saved["vectors"]
            except (OSError, ValueError, KeyError) as exc:
                print(f"Rebuilding the meaning examples: {exc}", file=sys.stderr)
        vectors = _unit(
            np.array([self._embed(t) for t in self._texts], dtype=np.float32)
        )
        if cache is not None:
            np.savez(cache, key=key, vectors=vectors)
        return vectors

    def match(self, text: str, *, named: bool, skip: str = "") -> Meaning:
        """Find the nearest example. named: the sentence holds an app's name.

        skip leaves out one label that would compete with the right one.
        """
        vector = _unit(np.array(self._embed(text), dtype=np.float32))
        scores = self._vectors @ vector
        best: dict[str, tuple[float, str]] = {}
        for label, example, score in zip(
            self._labels, self._texts, scores, strict=True
        ):
            if label == skip or (label in NAMED_EXAMPLES and not named):
                continue
            if score > best.get(label, (-1.0, ""))[0]:
                best[label] = (float(score), example)
        talk = best.pop(TALK)[0]
        ranked = sorted(best.items(), key=lambda item: item[1][0], reverse=True)
        label, (score, example) = ranked[0]
        rival = ranked[1][1][0] if len(ranked) > 1 else 0.0
        return Meaning(label, example, score, rival, talk)


def download_model(config: STTConfig) -> None:
    """Fetch the model (about 200 MB). Runs only when the user asks for it."""
    from moonshine_voice.download import get_embedding_model

    get_embedding_model(_MODEL, _VARIANT, cache_root=Path(config.models_dir))


def load_embedder(config: STTConfig, root: Path | None = None) -> Embed | None:
    """Load the model if it has been downloaded. Never downloads anything itself."""
    models = (root or Path()) / config.models_dir
    folder = models / _MODEL_FOLDER
    if not (folder / f"model_{_VARIANT}.ort").is_file():
        return None
    from moonshine_voice.embedding_model import EmbeddingModel

    return EmbeddingModel(folder, model_variant=_VARIANT).calculate_embedding


def cache_path(config: STTConfig, root: Path | None = None) -> Path:
    """Where the example numbers are kept, next to the models."""
    return (root or Path()) / config.models_dir / _CACHE_FILE
