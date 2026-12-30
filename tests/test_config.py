from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

from ultron.config import (
    AppConfig,
    AppEntry,
    AssistantConfig,
    AudioConfig,
    Config,
    ConfigError,
    ExecutorConfig,
    STTConfig,
    TelemetryConfig,
    load_config,
)

_VALID_EXECUTOR = (
    "[executor]\n"
    "dry_run = true\n"
    "focus_timeout_s = 5.0\n"
    "poll_interval_ms = 50\n"
    'browser_processes = ["chrome.exe", "firefox.exe"]\n'
    'no_type_processes = ["powershell.exe", "cmd.exe"]\nenter_processes = ["notepad.exe"]\n\n'
)

_VALID_APPS = (
    "[apps]\n"
    'chrome = { target = "chrome", window_title = "Google Chrome" }\n\n'
)

_VALID_AUDIO = (
    "[audio]\n"
    "sample_rate = 16000\n"
    "channels = 1\n"
    'ptt_key = "ctrl_r"\n'
    "min_duration_s = 0.3\n"
    "max_duration_s = 15.0\n"
    "beep = true\nmute_while_talking = true\n\n"
)

_VALID_STT = (
    "[stt]\n"
    'engine = "moonshine"\n'
    'language = "en"\n'
    'model_arch = "small_streaming"\n'
    'models_dir = "models"\n'
    'your_words = ["Lofi"]\n\n'
)

_VALID_NEW = (
    "[sites]\n"
    'github = "https://github.com"\n\n'
    "[assistant]\n"
    "match_meaning = true\n"
    "show_bar = true\n"
    "voice_replies = true\n"
    'voice = "default"\n'
    "voice_rate = 1\n"
    "answer_timeout_s = 10.0\n"
    "idle_timeout_min = 60.0\n\n"
)

_VALID_TAIL = _VALID_EXECUTOR + _VALID_APPS + _VALID_AUDIO + _VALID_STT + _VALID_NEW


def _write_toml(tmp_path: Path, content: str) -> Path:
    cfg_path = tmp_path / "config.toml"
    cfg_path.write_text(content, encoding="utf-8")
    return cfg_path


def test_load_valid_config_and_frozen(tmp_path: Path) -> None:
    cfg_path = _write_toml(
        tmp_path,
        '[app]\nlog_level = "DEBUG"\n\n'
        '[telemetry]\nlog_dir = "logs"\nlatency_file = "latency.jsonl"\n\n'
        + _VALID_TAIL,
    )
    cfg = load_config(cfg_path)
    assert cfg == Config(
        app=AppConfig(log_level="DEBUG"),
        telemetry=TelemetryConfig(log_dir="logs", latency_file="latency.jsonl"),
        executor=ExecutorConfig(
            dry_run=True,
            focus_timeout_s=5.0,
            poll_interval_ms=50,
            browser_processes=("chrome.exe", "firefox.exe"),
            no_type_processes=("powershell.exe", "cmd.exe"),
            enter_processes=("notepad.exe",),
        ),
        audio=AudioConfig(
            sample_rate=16000,
            channels=1,
            ptt_key="ctrl_r",
            min_duration_s=0.3,
            max_duration_s=15.0,
            beep=True,
        mute_while_talking=True,
        ),
        stt=STTConfig(
            engine="moonshine",
            language="en",
            model_arch="small_streaming",
            models_dir="models",
            your_words=("Lofi",),
        ),
        apps={"chrome": AppEntry(target="chrome", window_title="Google Chrome")},
        assistant=AssistantConfig(
            match_meaning=True,
            show_bar=True,
            voice_replies=True,
            voice="default",
            voice_rate=1,
            answer_timeout_s=10.0,
            idle_timeout_min=60.0,
        ),
        sites={"github": "https://github.com"},
    )
    with pytest.raises(FrozenInstanceError):
        cfg.app = AppConfig(log_level="INFO")  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        cfg.app.log_level = "INFO"  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        cfg.telemetry.log_dir = "other"  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        cfg.executor.dry_run = False  # type: ignore[misc]
    with pytest.raises(TypeError):
        cfg.apps["notepad"] = AppEntry(target="notepad.exe", window_title="Notepad")  # type: ignore[index]


def test_load_repo_root_config() -> None:
    repo_config = Path(__file__).resolve().parents[1] / "config.toml"
    cfg = load_config(repo_config)
    assert cfg.app.log_level == "INFO"
    assert cfg.telemetry.log_dir == "logs"
    assert cfg.telemetry.latency_file == "latency.jsonl"
    assert cfg.executor.dry_run is True
    assert cfg.executor.focus_timeout_s == 5.0
    assert cfg.executor.poll_interval_ms == 50
    assert cfg.executor.browser_processes == (
        "chrome.exe",
        "msedge.exe",
        "brave.exe",
        "firefox.exe",
    )
    assert {
        "windowsterminal.exe", "powershell.exe", "pwsh.exe", "cmd.exe", "conhost.exe",
        "mintty.exe", "putty.exe", "powershell_ise.exe", "wezterm-gui.exe", "alacritty.exe",
    } <= set(cfg.executor.no_type_processes)
    # Code editors have a terminal inside, and File Explorer's address bar starts programs.
    assert not {"code.exe", "cursor.exe", "explorer.exe"} & set(cfg.executor.enter_processes)
    assert cfg.audio == AudioConfig(
        sample_rate=16000,
        channels=1,
        ptt_key="f8",
        min_duration_s=0.3,
        max_duration_s=15.0,
        beep=True,
        mute_while_talking=True,
    )
    assert cfg.stt == STTConfig(
        engine="moonshine",
        language="en",
        model_arch="small_streaming",
        models_dir="models",
        your_words=("Lofi", "Paint", "Claude"),
    )
    assert set(cfg.apps) == {
        "chrome",
        "notepad",
        "calculator",
        "explorer",
        "vscode",
        "brave",
    }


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
        '[app]\nlog_level = "INFO"\n\n'
        '[telemetry]\nlog_dir = "logs"\nlatency_file = "latency.jsonl"\n\n'
        + _VALID_TAIL
        + '\n[extra]\nfoo = "bar"\n',
    )
    with pytest.raises(ConfigError, match="Unknown config section"):
        load_config(cfg_path)


@pytest.mark.parametrize(
    "toml_body",
    [
        '[app]\nlog_level = "INFO"\nlog_lvl = "DEBUG"\n\n'
        '[telemetry]\nlog_dir = "logs"\nlatency_file = "latency.jsonl"\n\n'
        + _VALID_TAIL,
        '[app]\nlog_level = "INFO"\n\n'
        '[telemetry]\nlog_dir = "logs"\nlatency_file = "latency.jsonl"\nextra = 1\n\n'
        + _VALID_TAIL,
        '[app]\nlog_level = "INFO"\n\n'
        '[telemetry]\nlog_dir = "logs"\nlatency_file = "latency.jsonl"\n\n'
        '[executor]\ndry_run = true\nfocus_timeout_s = 5.0\npoll_interval_ms = 50\n'
        'browser_processes = ["chrome.exe"]\nno_type_processes = ["cmd.exe"]\nenter_processes = ["notepad.exe"]\nextra = 1\n\n'
        + _VALID_APPS
        + _VALID_AUDIO
        + _VALID_STT + _VALID_NEW,
        '[app]\nlog_level = "INFO"\n\n'
        '[telemetry]\nlog_dir = "logs"\nlatency_file = "latency.jsonl"\n\n'
        + _VALID_EXECUTOR
        + '[apps]\nchrome = { target = "chrome", window_title = "Google Chrome", extra = "x" }\n\n'
        + _VALID_AUDIO
        + _VALID_STT + _VALID_NEW,
        '[app]\nlog_level = "INFO"\n\n'
        '[telemetry]\nlog_dir = "logs"\nlatency_file = "latency.jsonl"\n\n'
        + _VALID_EXECUTOR
        + _VALID_APPS
        + '[audio]\nsample_rate = 16000\nchannels = 1\nptt_key = "ctrl_r"\n'
        'min_duration_s = 0.3\nmax_duration_s = 15.0\nbeep = true\nmute_while_talking = true\nextra = 1\n\n'
        + _VALID_STT + _VALID_NEW,
        '[app]\nlog_level = "INFO"\n\n'
        '[telemetry]\nlog_dir = "logs"\nlatency_file = "latency.jsonl"\n\n'
        + _VALID_EXECUTOR
        + _VALID_APPS
        + _VALID_AUDIO
        + '[stt]\nengine = "moonshine"\nlanguage = "en"\nmodel_arch = "small_streaming"\nmodels_dir = "models"\nyour_words = []\nextra = 1\n\n' + _VALID_NEW,
    ],
)
def test_unknown_key_raises_config_error(tmp_path: Path, toml_body: str) -> None:
    cfg_path = _write_toml(tmp_path, toml_body)
    with pytest.raises(ConfigError, match="Unknown key"):
        load_config(cfg_path)


@pytest.mark.parametrize(
    "toml_body",
    [
        '[telemetry]\nlog_dir = "logs"\nlatency_file = "latency.jsonl"\n\n' + _VALID_TAIL,
        '[app]\nlog_level = "INFO"\n\n[telemetry]\nlog_dir = "logs"\n\n' + _VALID_TAIL,
        '[app]\nlog_level = "INFO"\n\n[telemetry]\nlog_dir = "logs"\nlatency_file = "latency.jsonl"\n\n'
        + _VALID_APPS
        + _VALID_AUDIO
        + _VALID_STT + _VALID_NEW,
        '[app]\nlog_level = "INFO"\n\n[telemetry]\nlog_dir = "logs"\nlatency_file = "latency.jsonl"\n\n'
        + _VALID_EXECUTOR
        + _VALID_AUDIO
        + _VALID_STT + _VALID_NEW,
        '[app]\nlog_level = "INFO"\n\n[telemetry]\nlog_dir = "logs"\nlatency_file = "latency.jsonl"\n\n'
        + _VALID_EXECUTOR
        + _VALID_APPS
        + _VALID_STT + _VALID_NEW,
        '[app]\nlog_level = "INFO"\n\n[telemetry]\nlog_dir = "logs"\nlatency_file = "latency.jsonl"\n\n'
        + _VALID_EXECUTOR
        + _VALID_APPS
        + _VALID_AUDIO,
        '[app]\nlog_level = "INFO"\n\n[telemetry]\nlog_dir = "logs"\nlatency_file = "latency.jsonl"\n\n'
        '[executor]\ndry_run = true\nfocus_timeout_s = 5.0\npoll_interval_ms = 50\n\n'
        + _VALID_APPS
        + _VALID_AUDIO
        + _VALID_STT + _VALID_NEW,
        '[app]\nlog_level = "INFO"\n\n[telemetry]\nlog_dir = "logs"\nlatency_file = "latency.jsonl"\n\n'
        + _VALID_EXECUTOR
        + '[apps]\nchrome = { target = "chrome" }\n\n'
        + _VALID_AUDIO
        + _VALID_STT + _VALID_NEW,
        '[app]\nlog_level = "INFO"\n\n[telemetry]\nlog_dir = "logs"\nlatency_file = "latency.jsonl"\n\n'
        + _VALID_EXECUTOR
        + _VALID_APPS
        + _VALID_AUDIO
        + '[stt]\nengine = "moonshine"\nlanguage = "en"\n',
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
        '[app]\nlog_level = 123\n\n[telemetry]\nlog_dir = "logs"\nlatency_file = "latency.jsonl"\n\n'
        + _VALID_TAIL,
        '[app]\nlog_level = "INFO"\n\n[telemetry]\nlog_dir = 99\nlatency_file = "latency.jsonl"\n\n'
        + _VALID_TAIL,
        'app = "invalid"\n\n[telemetry]\nlog_dir = "logs"\nlatency_file = "latency.jsonl"\n\n'
        + _VALID_TAIL,
        '[app]\nlog_level = "INFO"\n\n[telemetry]\nlog_dir = "logs"\nlatency_file = "latency.jsonl"\n\n'
        '[executor]\ndry_run = "yes"\nfocus_timeout_s = 5.0\npoll_interval_ms = 50\n'
        'browser_processes = ["chrome.exe"]\nno_type_processes = ["cmd.exe"]\nenter_processes = ["notepad.exe"]\n\n' + _VALID_APPS + _VALID_AUDIO + _VALID_STT + _VALID_NEW,
        '[app]\nlog_level = "INFO"\n\n[telemetry]\nlog_dir = "logs"\nlatency_file = "latency.jsonl"\n\n'
        '[executor]\ndry_run = true\nfocus_timeout_s = 0\npoll_interval_ms = 50\n'
        'browser_processes = ["chrome.exe"]\nno_type_processes = ["cmd.exe"]\nenter_processes = ["notepad.exe"]\n\n' + _VALID_APPS + _VALID_AUDIO + _VALID_STT + _VALID_NEW,
        '[app]\nlog_level = "INFO"\n\n[telemetry]\nlog_dir = "logs"\nlatency_file = "latency.jsonl"\n\n'
        '[executor]\ndry_run = true\nfocus_timeout_s = true\npoll_interval_ms = 50\n'
        'browser_processes = ["chrome.exe"]\nno_type_processes = ["cmd.exe"]\nenter_processes = ["notepad.exe"]\n\n' + _VALID_APPS + _VALID_AUDIO + _VALID_STT + _VALID_NEW,
        '[app]\nlog_level = "INFO"\n\n[telemetry]\nlog_dir = "logs"\nlatency_file = "latency.jsonl"\n\n'
        '[executor]\ndry_run = true\nfocus_timeout_s = 5.0\npoll_interval_ms = 0\n'
        'browser_processes = ["chrome.exe"]\nno_type_processes = ["cmd.exe"]\nenter_processes = ["notepad.exe"]\n\n' + _VALID_APPS + _VALID_AUDIO + _VALID_STT + _VALID_NEW,
        '[app]\nlog_level = "INFO"\n\n[telemetry]\nlog_dir = "logs"\nlatency_file = "latency.jsonl"\n\n'
        '[executor]\ndry_run = true\nfocus_timeout_s = 5.0\npoll_interval_ms = true\n'
        'browser_processes = ["chrome.exe"]\nno_type_processes = ["cmd.exe"]\nenter_processes = ["notepad.exe"]\n\n' + _VALID_APPS + _VALID_AUDIO + _VALID_STT + _VALID_NEW,
        '[app]\nlog_level = "INFO"\n\n[telemetry]\nlog_dir = "logs"\nlatency_file = "latency.jsonl"\n\n'
        '[executor]\ndry_run = true\nfocus_timeout_s = 5.0\npoll_interval_ms = 50\n'
        'browser_processes = "chrome.exe"\nno_type_processes = ["cmd.exe"]\nenter_processes = ["notepad.exe"]\n\n' + _VALID_APPS + _VALID_AUDIO + _VALID_STT + _VALID_NEW,
        '[app]\nlog_level = "INFO"\n\n[telemetry]\nlog_dir = "logs"\nlatency_file = "latency.jsonl"\n\n'
        '[executor]\ndry_run = true\nfocus_timeout_s = 5.0\npoll_interval_ms = 50\n'
        'browser_processes = [""]\nno_type_processes = ["cmd.exe"]\nenter_processes = ["notepad.exe"]\n\n' + _VALID_APPS + _VALID_AUDIO + _VALID_STT + _VALID_NEW,
        '[app]\nlog_level = "INFO"\n\n[telemetry]\nlog_dir = "logs"\nlatency_file = "latency.jsonl"\n\n'
        '[executor]\ndry_run = true\nfocus_timeout_s = 5.0\npoll_interval_ms = 50\n'
        'browser_processes = ["chrome.exe"]\nno_type_processes = "cmd.exe"\n\n' + _VALID_APPS + _VALID_AUDIO + _VALID_STT + _VALID_NEW,
        '[app]\nlog_level = "INFO"\n\n[telemetry]\nlog_dir = "logs"\nlatency_file = "latency.jsonl"\n\n'
        + _VALID_EXECUTOR
        + '[apps]\nchrome = "chrome"\n\n'
        + _VALID_AUDIO
        + _VALID_STT + _VALID_NEW,
        '[app]\nlog_level = "INFO"\n\n[telemetry]\nlog_dir = "logs"\nlatency_file = "latency.jsonl"\n\n'
        + _VALID_EXECUTOR
        + '[apps]\nchrome = { target = "", window_title = "Google Chrome" }\n\n'
        + _VALID_AUDIO
        + _VALID_STT + _VALID_NEW,
        '[app]\nlog_level = "INFO"\n\n[telemetry]\nlog_dir = "logs"\nlatency_file = "latency.jsonl"\n\n'
        + _VALID_EXECUTOR
        + _VALID_APPS
        + '[audio]\nsample_rate = 0\nchannels = 1\nptt_key = "ctrl_r"\nmin_duration_s = 0.3\nmax_duration_s = 15.0\nbeep = true\nmute_while_talking = true\n\n'
        + _VALID_STT + _VALID_NEW,
        '[app]\nlog_level = "INFO"\n\n[telemetry]\nlog_dir = "logs"\nlatency_file = "latency.jsonl"\n\n'
        + _VALID_EXECUTOR
        + _VALID_APPS
        + '[audio]\nsample_rate = 16000\nchannels = 1\nptt_key = "ctrl_r"\nmin_duration_s = 5.0\nmax_duration_s = 1.0\nbeep = true\nmute_while_talking = true\n\n'
        + _VALID_STT + _VALID_NEW,
        '[app]\nlog_level = "INFO"\n\n[telemetry]\nlog_dir = "logs"\nlatency_file = "latency.jsonl"\n\n'
        + _VALID_EXECUTOR
        + _VALID_APPS
        + '[audio]\nsample_rate = 16000\nchannels = 1\nptt_key = "ctrl_r"\nmin_duration_s = 0.3\nmax_duration_s = 15.0\nbeep = "yes"\n\n'
        + _VALID_STT + _VALID_NEW,
        '[app]\nlog_level = "INFO"\n\n[telemetry]\nlog_dir = "logs"\nlatency_file = "latency.jsonl"\n\n'
        + _VALID_EXECUTOR
        + _VALID_APPS
        + _VALID_AUDIO
        + '[stt]\nengine = 123\nlanguage = "en"\nmodel_arch = "small_streaming"\nmodels_dir = "models"\n',
        '[app]\nlog_level = "INFO"\n\n[telemetry]\nlog_dir = "logs"\nlatency_file = "latency.jsonl"\n\n'
        + _VALID_EXECUTOR
        + _VALID_APPS
        + _VALID_AUDIO
        + '[stt]\nengine = "moonshine"\nlanguage = "en"\nmodel_arch = ""\nmodels_dir = "models"\n',
    ],
)
def test_wrong_type_or_bounds_raises_config_error(tmp_path: Path, toml_body: str) -> None:
    cfg_path = _write_toml(tmp_path, toml_body)
    with pytest.raises(ConfigError):
        load_config(cfg_path)


@pytest.mark.parametrize("bad_level", ["TRACE", "info", "CRITICAL", ""])
def test_invalid_log_level_raises_config_error(tmp_path: Path, bad_level: str) -> None:
    cfg_path = _write_toml(
        tmp_path,
        f'[app]\nlog_level = "{bad_level}"\n\n'
        '[telemetry]\nlog_dir = "logs"\nlatency_file = "latency.jsonl"\n\n'
        + _VALID_TAIL,
    )
    with pytest.raises(ConfigError):
        load_config(cfg_path)


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ("https://github.com", "http://github.com", "https"),
        ("https://github.com", "file:///C:/Windows", "https"),
        ('github = "https', 'chrome = "https', "both"),
        ("voice_rate = 1", "voice_rate = 11", "between"),
        ("voice_rate = 1", "voice_rate = true", "expected int"),
        ("answer_timeout_s = 10.0", "answer_timeout_s = 0", "> 0"),
        ('voice = "default"', 'voice = " "', "empty"),
    ],
)
def test_bad_site_and_assistant_values(
    tmp_path: Path, old: str, new: str, message: str
) -> None:
    body = (
        '[app]\nlog_level = "INFO"\n\n'
        '[telemetry]\nlog_dir = "logs"\nlatency_file = "latency.jsonl"\n\n' + _VALID_TAIL
    )
    assert old in body
    with pytest.raises(ConfigError, match=message):
        load_config(_write_toml(tmp_path, body.replace(old, new)))
