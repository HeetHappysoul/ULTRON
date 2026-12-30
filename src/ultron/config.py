import math
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Any

_VALID_LOG_LEVELS = frozenset({"DEBUG", "INFO", "WARNING", "ERROR"})
_EXPECTED_SECTIONS = frozenset(
    {"app", "telemetry", "executor", "apps", "sites", "audio", "stt", "assistant"}
)
_EXPECTED_APP_KEYS = frozenset({"log_level"})
_EXPECTED_TELEMETRY_KEYS = frozenset({"log_dir", "latency_file"})
_EXPECTED_EXECUTOR_KEYS = frozenset(
    {
        "dry_run",
        "focus_timeout_s",
        "poll_interval_ms",
        "browser_processes",
        "no_type_processes",
        "enter_processes",
    }
)
_EXPECTED_APP_ENTRY_KEYS = frozenset({"target", "window_title"})
_EXPECTED_AUDIO_KEYS = frozenset(
    {
        "sample_rate",
        "channels",
        "ptt_key",
        "min_duration_s",
        "max_duration_s",
        "beep",
        "mute_while_talking",
    }
)
_EXPECTED_STT_KEYS = frozenset(
    {"engine", "language", "model_arch", "models_dir", "your_words"}
)
_EXPECTED_ASSISTANT_KEYS = frozenset(
    {
        "match_meaning",
        "show_bar",
        "voice_replies",
        "voice",
        "voice_rate",
        "answer_timeout_s",
        "idle_timeout_min",
    }
)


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
class ExecutorConfig:
    """Executor runtime configuration."""

    dry_run: bool
    focus_timeout_s: float
    poll_interval_ms: int
    browser_processes: tuple[str, ...]
    no_type_processes: tuple[str, ...]
    enter_processes: tuple[str, ...]


@dataclass(frozen=True)
class AppEntry:
    """Allowed application target and expected window title."""

    target: str
    window_title: str


@dataclass(frozen=True)
class AudioConfig:
    """Push-to-talk audio configuration."""

    sample_rate: int
    channels: int
    ptt_key: str
    min_duration_s: float
    max_duration_s: float
    beep: bool
    mute_while_talking: bool


@dataclass(frozen=True)
class STTConfig:
    """Speech-to-text configuration."""

    engine: str
    language: str
    model_arch: str
    models_dir: str
    your_words: tuple[str, ...] = ()


@dataclass(frozen=True)
class AssistantConfig:
    """Spoken replies and session limits for the always-running assistant."""

    match_meaning: bool
    show_bar: bool
    voice_replies: bool
    voice: str
    voice_rate: int
    answer_timeout_s: float
    idle_timeout_min: float


@dataclass(frozen=True)
class Config:
    """Top-level Ultron configuration."""

    app: AppConfig
    telemetry: TelemetryConfig
    executor: ExecutorConfig
    audio: AudioConfig
    stt: STTConfig
    assistant: AssistantConfig
    apps: Mapping[str, AppEntry] = field(default_factory=lambda: MappingProxyType({}))
    sites: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        if not isinstance(self.sites, MappingProxyType):
            object.__setattr__(self, "sites", MappingProxyType(dict(self.sites)))
        if not isinstance(self.apps, MappingProxyType):
            object.__setattr__(self, "apps", MappingProxyType(dict(self.apps)))


def _validate_keys(
    table: dict[str, Any],
    section_label: str,
    expected_keys: frozenset[str],
) -> dict[str, Any]:
    unknown_keys = sorted(set(table) - expected_keys)
    if unknown_keys:
        raise ConfigError(
            f"Unknown key(s) in {section_label}: {', '.join(unknown_keys)}"
        )

    missing_keys = sorted(expected_keys - set(table))
    if missing_keys:
        raise ConfigError(
            f"Missing required key(s) in {section_label}: {', '.join(missing_keys)}"
        )
    return table


def _validate_table(
    raw: dict[str, Any],
    section: str,
    expected_keys: frozenset[str] | None,
) -> dict[str, Any]:
    if section not in raw:
        raise ConfigError(f"Missing required config section: [{section}]")
    table = raw[section]
    if not isinstance(table, dict):
        raise ConfigError(f"Config section [{section}] must be a table")
    if expected_keys is not None:
        return _validate_keys(table, f"[{section}]", expected_keys)
    return table


def _require_non_empty_str(table: dict[str, Any], section: str, key: str) -> str:
    value = table[key]
    if not isinstance(value, str):
        raise ConfigError(
            f"Invalid type for {section}.{key}: expected str, got {type(value).__name__}"
        )
    if not value.strip():
        raise ConfigError(f"{section}.{key} must not be empty")
    return value


def _require_bool(table: dict[str, Any], section: str, key: str) -> bool:
    value = table[key]
    if not isinstance(value, bool):
        raise ConfigError(
            f"Invalid type for {section}.{key}: expected bool, got {type(value).__name__}"
        )
    return value


def _require_positive_float(table: dict[str, Any], section: str, key: str) -> float:
    value = table[key]
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ConfigError(
            f"Invalid type for {section}.{key}: expected float, got {type(value).__name__}"
        )
    result = float(value)
    if not math.isfinite(result) or result <= 0:
        raise ConfigError(f"{section}.{key} must be > 0")
    return result


def _require_positive_int(table: dict[str, Any], section: str, key: str) -> int:
    value = table[key]
    if isinstance(value, bool) or not isinstance(value, int):
        raise ConfigError(
            f"Invalid type for {section}.{key}: expected int, got {type(value).__name__}"
        )
    if value <= 0:
        raise ConfigError(f"{section}.{key} must be > 0")
    return value


def _require_str_tuple(
    table: dict[str, Any], section: str, key: str
) -> tuple[str, ...]:
    value = table[key]
    if not isinstance(value, list):
        raise ConfigError(
            f"Invalid type for {section}.{key}: expected list, got {type(value).__name__}"
        )
    items: list[str] = []
    for index, item in enumerate(value):
        if not isinstance(item, str):
            raise ConfigError(
                f"Invalid type for {section}.{key}[{index}]: expected str, got {type(item).__name__}"
            )
        if not item.strip():
            raise ConfigError(f"{section}.{key}[{index}] must not be empty")
        items.append(item)
    return tuple(items)


def _parse_apps(apps_table: dict[str, Any]) -> Mapping[str, AppEntry]:
    parsed: dict[str, AppEntry] = {}
    for app_name, raw_entry in apps_table.items():
        if not isinstance(app_name, str) or not app_name.strip():
            raise ConfigError("App name in [apps] must be a non-empty string")
        if not isinstance(raw_entry, dict):
            raise ConfigError(f"Entry [apps.{app_name}] must be a table")
        _validate_keys(raw_entry, f"[apps.{app_name}]", _EXPECTED_APP_ENTRY_KEYS)
        target = _require_non_empty_str(raw_entry, f"[apps.{app_name}]", "target")
        window_title = _require_non_empty_str(
            raw_entry, f"[apps.{app_name}]", "window_title"
        )
        parsed[app_name] = AppEntry(target=target, window_title=window_title)
    return MappingProxyType(parsed)


def _parse_sites(sites_table: dict[str, Any]) -> Mapping[str, str]:
    parsed: dict[str, str] = {}
    for name in sites_table:
        if not name.strip():
            raise ConfigError("Site name in [sites] must be a non-empty string")
        url = _require_non_empty_str(sites_table, "[sites]", name)
        if not url.startswith("https://") or any(ch.isspace() for ch in url):
            raise ConfigError(f"[sites].{name} must be an https:// address")
        parsed[name] = url
    return MappingProxyType(parsed)


def _parse_assistant(table: dict[str, Any]) -> AssistantConfig:
    rate = table["voice_rate"]
    if isinstance(rate, bool) or not isinstance(rate, int):
        raise ConfigError(
            f"Invalid type for [assistant].voice_rate: expected int, got {type(rate).__name__}"
        )
    if not -10 <= rate <= 10:
        raise ConfigError("[assistant].voice_rate must be between -10 and 10")
    return AssistantConfig(
        match_meaning=_require_bool(table, "[assistant]", "match_meaning"),
        show_bar=_require_bool(table, "[assistant]", "show_bar"),
        voice_replies=_require_bool(table, "[assistant]", "voice_replies"),
        voice=_require_non_empty_str(table, "[assistant]", "voice"),
        voice_rate=rate,
        answer_timeout_s=_require_positive_float(
            table, "[assistant]", "answer_timeout_s"
        ),
        idle_timeout_min=_require_positive_float(
            table, "[assistant]", "idle_timeout_min"
        ),
    )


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
    executor_table = _validate_table(raw, "executor", _EXPECTED_EXECUTOR_KEYS)
    apps_table = _validate_table(raw, "apps", None)
    audio_table = _validate_table(raw, "audio", _EXPECTED_AUDIO_KEYS)
    stt_table = _validate_table(raw, "stt", _EXPECTED_STT_KEYS)
    sites_table = _validate_table(raw, "sites", None)
    assistant_table = _validate_table(raw, "assistant", _EXPECTED_ASSISTANT_KEYS)

    log_level = _require_non_empty_str(app_table, "[app]", "log_level")
    if log_level not in _VALID_LOG_LEVELS:
        allowed = ", ".join(sorted(_VALID_LOG_LEVELS))
        raise ConfigError(
            f"Invalid [app].log_level {log_level!r}; expected one of: {allowed}"
        )

    log_dir = _require_non_empty_str(telemetry_table, "[telemetry]", "log_dir")
    latency_file = _require_non_empty_str(
        telemetry_table, "[telemetry]", "latency_file"
    )

    executor_cfg = ExecutorConfig(
        dry_run=_require_bool(executor_table, "[executor]", "dry_run"),
        focus_timeout_s=_require_positive_float(
            executor_table, "[executor]", "focus_timeout_s"
        ),
        poll_interval_ms=_require_positive_int(
            executor_table, "[executor]", "poll_interval_ms"
        ),
        browser_processes=_require_str_tuple(
            executor_table, "[executor]", "browser_processes"
        ),
        no_type_processes=_require_str_tuple(
            executor_table, "[executor]", "no_type_processes"
        ),
        enter_processes=_require_str_tuple(
            executor_table, "[executor]", "enter_processes"
        ),
    )

    apps_cfg = _parse_apps(apps_table)

    min_duration_s = _require_positive_float(audio_table, "[audio]", "min_duration_s")
    max_duration_s = _require_positive_float(audio_table, "[audio]", "max_duration_s")
    if max_duration_s < min_duration_s:
        raise ConfigError("[audio].max_duration_s must be >= [audio].min_duration_s")

    audio_cfg = AudioConfig(
        sample_rate=_require_positive_int(audio_table, "[audio]", "sample_rate"),
        channels=_require_positive_int(audio_table, "[audio]", "channels"),
        ptt_key=_require_non_empty_str(audio_table, "[audio]", "ptt_key"),
        min_duration_s=min_duration_s,
        max_duration_s=max_duration_s,
        beep=_require_bool(audio_table, "[audio]", "beep"),
        mute_while_talking=_require_bool(
            audio_table, "[audio]", "mute_while_talking"
        ),
    )

    stt_cfg = STTConfig(
        engine=_require_non_empty_str(stt_table, "[stt]", "engine"),
        language=_require_non_empty_str(stt_table, "[stt]", "language"),
        model_arch=_require_non_empty_str(stt_table, "[stt]", "model_arch"),
        models_dir=_require_non_empty_str(stt_table, "[stt]", "models_dir"),
        your_words=_require_str_tuple(stt_table, "[stt]", "your_words"),
    )

    sites_cfg = _parse_sites(sites_table)
    clashes = sorted(set(sites_cfg) & set(apps_cfg))
    if clashes:
        raise ConfigError(f"Name(s) in both [apps] and [sites]: {', '.join(clashes)}")

    return Config(
        app=AppConfig(log_level=log_level),
        telemetry=TelemetryConfig(log_dir=log_dir, latency_file=latency_file),
        executor=executor_cfg,
        audio=audio_cfg,
        stt=stt_cfg,
        assistant=_parse_assistant(assistant_table),
        apps=apps_cfg,
        sites=sites_cfg,
    )
