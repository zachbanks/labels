"""The TOML config file."""

from pathlib import Path

import pytest

from labels.config import Config, ConfigError, load_config


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "config.toml"
    path.write_text(text, encoding="utf-8")
    return path


def test_a_missing_file_gives_the_defaults(tmp_path: Path) -> None:
    config = load_config(tmp_path / "none.toml")

    assert config == Config()
    assert config.api.default_template == "time"
    assert config.api.job_timeout_seconds == 120


def test_values_in_the_file_replace_the_defaults(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        '[api]\ndefault_template = ""\nport = 9000\n[agent]\npoll_seconds = 1\n[printers]\ndesk = "ble:AA-BB"\n',
    )

    config = load_config(path)

    assert (config.api.default_template, config.api.port) == ("", 9000)
    assert config.agent.poll_seconds == 1
    assert config.printers == {"desk": "ble:AA-BB"}


def test_a_time_setting_takes_a_fraction_of_a_second(tmp_path: Path) -> None:
    config = load_config(write(tmp_path, "[agent]\npoll_seconds = 0.5\nreconnect_seconds = 3\n"))

    assert (config.agent.poll_seconds, config.agent.reconnect_seconds) == (0.5, 3)


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        ("[api]\nprot = 1\n", "prot"),
        ('[api]\ndefault_template = "nope"\n', "nope"),
        ('[api]\nport = "x"\n', "port"),
        ("[api]\nport = 1.5\n", "port"),
        ("[api]\nheartbeat_seconds = true\n", "heartbeat_seconds"),
        ("[api]\nborder = 1\n", "border"),
        ("[printers]\ndesk = 5\n", "desk"),
        ("[api\n", "TOML"),
    ],
)
def test_a_bad_file_is_refused_with_the_reason(tmp_path: Path, text: str, problem: str) -> None:
    with pytest.raises(ConfigError, match=problem):
        load_config(write(tmp_path, text))
