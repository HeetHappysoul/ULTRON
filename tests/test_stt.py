import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from numpy.typing import NDArray

from ultron.audio import save_wav
from ultron.config import STTConfig
from ultron.stt import (
    MoonshineSTT,
    STTEngine,
    STTError,
    TranscriptResult,
    clean_transcript,
    int16_to_float32,
    load_wav_int16,
    main,
)


@dataclass(frozen=True)
class _FakeLine:
    text: str


@dataclass(frozen=True)
class _FakeTranscript:
    lines: list[_FakeLine]


class _FakeMoonshineTranscriber:
    def __init__(self, responses: list[list[str]]) -> None:
        self._responses = list(responses)
        self.calls: list[tuple[NDArray[np.float32], int]] = []

    def transcribe_without_streaming(
        self, audio: NDArray[np.float32], sample_rate: int
    ) -> _FakeTranscript:
        self.calls.append((audio.copy(), sample_rate))
        if len(self.calls) == 1:
            return _FakeTranscript(lines=[])  # warm-up response
        lines = self._responses.pop(0) if self._responses else []
        return _FakeTranscript(lines=[_FakeLine(text=line) for line in lines])


def _stt_config(models_dir: str = "models", engine: str = "moonshine") -> STTConfig:
    return STTConfig(
        engine=engine,
        language="en",
        model_arch="small_streaming",
        models_dir=models_dir,
    )


def test_int16_to_float32_conversion() -> None:
    pcm = np.array([-32768, 0, 16384, 32767], dtype=np.int16)
    converted = int16_to_float32(pcm)
    assert converted.dtype == np.float32
    assert converted[0] == pytest.approx(-1.0)
    assert converted[1] == pytest.approx(0.0)
    assert converted[2] == pytest.approx(0.5)
    assert converted[3] == pytest.approx(32767 / 32768.0)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("", ""),
        ("   ", ""),
        ("...", ""),
        (", . ! ?", ""),
        ("  — ?! ", ""),
        ("  open chrome.  ", "open chrome."),
    ],
)
def test_clean_transcript_handles_empty_and_punctuation(
    raw: str, expected: str
) -> None:
    assert clean_transcript(raw) == expected


def test_moonshine_stt_warmup_once_and_transcribe(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("MOONSHINE_VOICE_CACHE", raising=False)
    fake = _FakeMoonshineTranscriber([["  open chrome  ", "please "]])
    factory_calls = 0

    def factory(_cfg: STTConfig, _models_dir: Path) -> _FakeMoonshineTranscriber:
        nonlocal factory_calls
        factory_calls += 1
        return fake

    stt: STTEngine = MoonshineSTT(
        _stt_config(),
        models_root=tmp_path,
        transcriber_factory=factory,
    )
    stt.load()
    stt.load()  # second load() must not re-run warm-up

    assert factory_calls == 1
    assert len(fake.calls) == 1
    warmup_audio, warmup_rate = fake.calls[0]
    assert warmup_audio.dtype == np.float32
    assert len(warmup_audio) == 8000
    assert np.all(warmup_audio == 0.0)
    assert warmup_rate == 16000
    assert os.environ["MOONSHINE_VOICE_CACHE"] == str((tmp_path / "models").resolve())

    clip = np.array([16384, -16384, 0], dtype=np.int16)
    result = stt.transcribe(clip)
    assert isinstance(result, TranscriptResult)
    assert result.text == "open chrome please"
    assert result.engine == "moonshine"
    assert result.stt_ms >= 0.0
    assert len(fake.calls) == 2
    assert fake.calls[1][0].dtype == np.float32
    assert fake.calls[1][0][0] == pytest.approx(0.5)


def test_moonshine_stt_empty_and_punctuation_only_return_empty_string(
    tmp_path: Path,
) -> None:
    fake = _FakeMoonshineTranscriber([["..."], ["  , ! ?  "]])
    stt = MoonshineSTT(
        _stt_config(),
        models_root=tmp_path,
        transcriber_factory=lambda _c, _d: fake,
    )
    stt.load()

    empty_res = stt.transcribe(np.empty(0, dtype=np.int16))
    assert empty_res.text == ""
    assert empty_res.stt_ms == 0.0
    assert len(fake.calls) == 1  # only warm-up ran

    punct_a = stt.transcribe(np.array([100, -100], dtype=np.int16))
    punct_b = stt.transcribe(np.array([100, -100], dtype=np.int16))
    assert punct_a.text == ""
    assert punct_b.text == ""


def test_moonshine_stt_load_failure_raises_stt_error(tmp_path: Path) -> None:
    def failing_factory(_cfg: STTConfig, _dir: Path) -> object:
        raise OSError("missing model file")

    stt = MoonshineSTT(
        _stt_config(),
        models_root=tmp_path,
        transcriber_factory=failing_factory,
    )
    with pytest.raises(STTError, match="Failed to load Moonshine STT"):
        stt.load()

    with pytest.raises(STTError, match="not loaded"):
        stt.transcribe(np.array([1, 2], dtype=np.int16))


def test_moonshine_stt_unsupported_engine_raises_stt_error(tmp_path: Path) -> None:
    stt = MoonshineSTT(_stt_config(engine="whisper"), models_root=tmp_path)
    with pytest.raises(STTError, match="Unsupported STT engine"):
        stt.load()


def test_load_wav_int16_and_cli_file_and_listen_refusal(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    wav_path = tmp_path / "sample.wav"
    samples = np.array([0, 1000, -1000, 500], dtype=np.int16)
    save_wav(wav_path, samples, sample_rate=16000, channels=1)

    loaded, rate = load_wav_int16(wav_path)
    assert rate == 16000
    assert np.array_equal(loaded, samples)

    class _FakeEngine:
        def __init__(self, _cfg: STTConfig) -> None:
            pass

        def load(self) -> None:
            pass

        def transcribe(self, _audio: NDArray[np.int16]) -> TranscriptResult:
            return TranscriptResult(text="open chrome", engine="moonshine", stt_ms=4.2)

    monkeypatch.setattr("ultron.stt.MoonshineSTT", _FakeEngine)
    repo_config = Path(__file__).resolve().parents[1] / "config.toml"
    assert main(["--config", str(repo_config), "--file", str(wav_path)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["text"] == "open chrome"
    assert out["stt_ms"] == 4.2

    monkeypatch.setattr(sys, "platform", "linux")
    assert main(["--config", str(repo_config), "--listen"]) == 1
    assert "only supported on Windows" in capsys.readouterr().err


def test_stt_cli_keyboard_interrupt_prints_stopped(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def raise_interrupt(_path: Path) -> object:
        raise KeyboardInterrupt

    monkeypatch.setattr("ultron.stt.load_config", raise_interrupt)
    assert main(["--listen"]) == 130
    assert capsys.readouterr().out.strip() == "Stopped."


def test_word_hints_are_sent_and_optional(tmp_path: Path) -> None:
    class _Transcriber:
        def __init__(self, fail: bool) -> None:
            self.fail, self.terms = fail, []

        def set_keyterms(self, terms: list[str]) -> None:
            if self.fail:
                raise RuntimeError("not a streaming model")
            self.terms = terms

        def transcribe_without_streaming(self, *_args: object) -> SimpleNamespace:
            return SimpleNamespace(lines=[])

    for fail, expected in ((False, ["Ultron"]), (True, [])):
        fake = _Transcriber(fail)
        stt = MoonshineSTT(
            _stt_config(),
            models_root=tmp_path,
            transcriber_factory=lambda _cfg, _dir, fake=fake: fake,
            key_terms=["Ultron"],
        )
        stt.load()
        assert fake.terms == expected


@pytest.mark.parametrize(
    ("heard", "clean"),
    [
        ("you What time is it?", "What time is it?"),
        ("you Open. Been.", "Open. Been."),
        ("you tube", "you tube"),
        ("You can close it", "You can close it"),
        ("you I think", "you I think"),
    ],
)
def test_stray_you_is_removed_only_before_a_new_sentence(heard: str, clean: str) -> None:
    assert clean_transcript(heard) == clean


def test_a_pause_is_added_so_the_last_word_is_finished(tmp_path: Path) -> None:
    received: list[int] = []

    class _Transcriber:
        def transcribe_without_streaming(self, samples: object, _rate: int) -> SimpleNamespace:
            received.append(len(samples))  # type: ignore[arg-type]
            return SimpleNamespace(lines=[])

    stt = MoonshineSTT(
        _stt_config(), models_root=tmp_path, transcriber_factory=lambda *_: _Transcriber()
    )
    stt.load()
    stt.transcribe(np.ones(1600, dtype=np.int16))
    assert received[-1] == 1600 + 6400


def test_second_listen_uses_its_own_words_and_strength(tmp_path: Path) -> None:
    made: list[tuple] = []

    class _Transcriber:
        def __init__(self, name: str) -> None:
            self.name, self.terms = name, []

        def set_keyterms(self, terms: list[str]) -> None:
            self.terms = terms

        def transcribe_without_streaming(self, *_args: object) -> SimpleNamespace:
            return SimpleNamespace(lines=[SimpleNamespace(text=self.name)])

    def _factory(_cfg: STTConfig, _dir: Path, *boost: int) -> _Transcriber:
        made.append(boost)
        return _Transcriber("second" if boost else "first")

    stt = MoonshineSTT(
        _stt_config(), models_root=tmp_path, transcriber_factory=_factory, second_terms=["tab"]
    )
    stt.load()
    clip = np.ones(1600, dtype=np.int16)
    assert (stt.transcribe(clip).text, stt.listen_again(clip).text) == ("first", "second")
    assert made == [(), (4,)]
