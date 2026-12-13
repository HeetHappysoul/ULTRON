from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

from ultron.config import AppConfig, Config, ConfigError, TelemetryConfig, load_config


def _write_toml(tmp_path: Path, content: str) -> Path:
    cfg_path = tmp_path / "config.toml"
    cfg_path.write_text(content, encoding="utf-8")
    return cfg_path


def test_load_valid_config_and_frozen(tmp_path: Path) -> None:
    cfg_path = _write_toml(
        tmp_path,
        '[app]\nlog_level = "DEBUG"\n\n[telemetry]\nlog_dir = "logs"\nlatency_file = "latency.jsonl"\n',
    )
    cfg = load_config(cfg_path)
    assert cfg == Config(
        app=AppConfig(log_level="DEBUG"),
        telemetry=TelemetryConfig(log_dir="logs", latency_file="latency.jsonl"),
    )
    with pytest.raises(FrozenInstanceError):
        cfg.app = AppConfig(log_level="INFO")  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        cfg.app.log_level = "INFO"  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        cfg.telemetry.log_dir = "other"  # type: ignore[misc]


def test_load_repo_root_config() -> None:
    repo_config = Path(__file__).resolve().parents[1] / "config.toml"
    cfg = load_config(repo_config)
    assert cfg.app.log_level == "INFO"
    assert cfg.telemetry.log_dir == "logs"
    assert cfg.telemetry.latency_file == "latency.jsonl"


def test_missing_file_raises_config_error(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="not found"):
        load_config(tmp_path / "missing.toml")


def test_directory_path_raises_config_error(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="not a file"):
        load_config(tmp_path)


def test_invalid_toml_raises_config_error(tmp_path: Path) -> None:
    cfg_path = _write_toml(tmp_path, '[app]\nlog_level = "INFO\n')
    with pytest.raises(ConfigError, match="Invalid TOML"):
        load_config(cfg_path)


def test_unknown_section_raises_config_error(tmp_path: Path) -> None:
    cfg_path = _write_toml(
        tmp_path,
        '[app]\nlog_level = "INFO"\n\n[telemetry]\nlog_dir = "logs"\nlatency_file = "latency.jsonl"\n\n[extra]\nfoo = "bar"\n',
    )
    with pytest.raises(ConfigError, match="Unknown config section"):
        load_config(cfg_path)


@pytest.mark.parametrize(
    "toml_body",
    [
        '[app]\nlog_level = "INFO"\nlog_lvl = "DEBUG"\n\n[telemetry]\nlog_dir = "logs"\nlatency_file = "latency.jsonl"\n',
        '[app]\nlog_level = "INFO"\n\n[telemetry]\nlog_dir = "logs"\nlatency_file = "latency.jsonl"\nextra = 1\n',
    ],
)
def test_unknown_key_raises_config_error(tmp_path: Path, toml_body: str) -> None:
    cfg_path = _write_toml(tmp_path, toml_body)
    with pytest.raises(ConfigError, match="Unknown key"):
        load_config(cfg_path)


@pytest.mark.parametrize(
    "toml_body",
    [
        '[telemetry]\nlog_dir = "logs"\nlatency_file = "latency.jsonl"\n',
        '[app]\nlog_level = "INFO"\n\n[telemetry]\nlog_dir = "logs"\n',
    ],
)
def test_missing_section_or_key_raises_config_error(
    tmp_path: Path, toml_body: str
) -> None:
    cfg_path = _write_toml(tmp_path, toml_body)
    with pytest.raises(ConfigError, match="Missing required"):
        load_config(cfg_path)


@pytest.mark.parametrize(
    "toml_body",
    [
        '[app]\nlog_level = 123\n\n[telemetry]\nlog_dir = "logs"\nlatency_file = "latency.jsonl"\n',
        '[app]\nlog_level = "INFO"\n\n[telemetry]\nlog_dir = 99\nlatency_file = "latency.jsonl"\n',
        'app = "invalid"\n\n[telemetry]\nlog_dir = "logs"\nlatency_file = "latency.jsonl"\n',
    ],
)
def test_wrong_type_raises_config_error(tmp_path: Path, toml_body: str) -> None:
    cfg_path = _write_toml(tmp_path, toml_body)
    with pytest.raises(ConfigError):
        load_config(cfg_path)


@pytest.mark.parametrize("bad_level", ["TRACE", "info", "CRITICAL", ""])
def test_invalid_log_level_raises_config_error(tmp_path: Path, bad_level: str) -> None:
    cfg_path = _write_toml(
        tmp_path,
        f'[app]\nlog_level = "{bad_level}"\n\n[telemetry]\nlog_dir = "logs"\nlatency_file = "latency.jsonl"\n',
    )
    with pytest.raises(ConfigError):
        load_config(cfg_path)
