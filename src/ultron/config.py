import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_VALID_LOG_LEVELS = frozenset({"DEBUG", "INFO", "WARNING", "ERROR"})
_EXPECTED_SECTIONS = frozenset({"app", "telemetry"})
_EXPECTED_APP_KEYS = frozenset({"log_level"})
_EXPECTED_TELEMETRY_KEYS = frozenset({"log_dir", "latency_file"})


class ConfigError(Exception):
    """Raised when configuration loading or validation fails."""


@dataclass(frozen=True)
class AppConfig:
    """Application-level configuration."""

    log_level: str


@dataclass(frozen=True)
class TelemetryConfig:
    """Telemetry output configuration."""

    log_dir: str
    latency_file: str


@dataclass(frozen=True)
class Config:
    """Top-level Ultron configuration."""

    app: AppConfig
    telemetry: TelemetryConfig


def _validate_table(
    raw: dict[str, Any],
    section: str,
    expected_keys: frozenset[str],
) -> dict[str, Any]:
    if section not in raw:
        raise ConfigError(f"Missing required config section: [{section}]")
    table = raw[section]
    if not isinstance(table, dict):
        raise ConfigError(f"Config section [{section}] must be a table")

    unknown_keys = sorted(set(table) - expected_keys)
    if unknown_keys:
        raise ConfigError(f"Unknown key(s) in [{section}]: {', '.join(unknown_keys)}")

    missing_keys = sorted(expected_keys - set(table))
    if missing_keys:
        raise ConfigError(
            f"Missing required key(s) in [{section}]: {', '.join(missing_keys)}"
        )
    return table


def _require_non_empty_str(table: dict[str, Any], section: str, key: str) -> str:
    value = table[key]
    if not isinstance(value, str):
        raise ConfigError(
            f"Invalid type for [{section}].{key}: expected str, got {type(value).__name__}"
        )
    if not value.strip():
        raise ConfigError(f"[{section}].{key} must not be empty")
    return value


def load_config(path: Path) -> Config:
    """Load and validate configuration from a TOML file."""
    config_path = Path(path)
    if not config_path.exists():
        raise ConfigError(f"Config file not found: {config_path}")
    if not config_path.is_file():
        raise ConfigError(f"Config path is not a file: {config_path}")

    try:
        with config_path.open("rb") as handle:
            raw = tomllib.load(handle)
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"Invalid TOML in {config_path}: {exc}") from exc
    except OSError as exc:
        raise ConfigError(f"Failed to read config file {config_path}: {exc}") from exc

    unknown_sections = sorted(set(raw) - _EXPECTED_SECTIONS)
    if unknown_sections:
        raise ConfigError(f"Unknown config section(s): {', '.join(unknown_sections)}")

    app_table = _validate_table(raw, "app", _EXPECTED_APP_KEYS)
    telemetry_table = _validate_table(raw, "telemetry", _EXPECTED_TELEMETRY_KEYS)

    log_level = _require_non_empty_str(app_table, "app", "log_level")
    if log_level not in _VALID_LOG_LEVELS:
        allowed = ", ".join(sorted(_VALID_LOG_LEVELS))
        raise ConfigError(
            f"Invalid [app].log_level {log_level!r}; expected one of: {allowed}"
        )

    log_dir = _require_non_empty_str(telemetry_table, "telemetry", "log_dir")
    latency_file = _require_non_empty_str(
        telemetry_table, "telemetry", "latency_file"
    )

    return Config(
        app=AppConfig(log_level=log_level),
        telemetry=TelemetryConfig(log_dir=log_dir, latency_file=latency_file),
    )
