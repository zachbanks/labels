"""The config file (TOML) and the secrets (environment)."""

from __future__ import annotations

import dataclasses
import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import TypeVar

from labels.core import TEMPLATES

CONFIG_PATH_ENV = "LABELS_CONFIG"
DEFAULT_CONFIG_PATH = Path("~/.config/labels/config.toml")
CLIENT_TOKEN_ENV = "LABELS_CLIENT_TOKEN"
AGENT_TOKEN_ENV = "LABELS_AGENT_TOKEN"
API_HEARTBEAT_URL_ENV = "LABELS_API_HEARTBEAT_URL"
AGENT_HEARTBEAT_URL_ENV = "LABELS_AGENT_HEARTBEAT_URL"


_SETTING_TYPES = {"str": str, "int": int, "float": float, "bool": bool}
_TYPE_NAMES = {str: "text", int: "a whole number", float: "a number", bool: "true or false"}
Table = TypeVar("Table", "ApiConfig", "AgentConfig")


class ConfigError(Exception):
    """The config or a secret is wrong. The message tells the user what to change."""


@dataclass(frozen=True)
class ApiConfig:
    """Settings for the REST API.

    Attributes:
        host: The address to listen on. Keep 127.0.0.1 behind `tailscale serve`.
        port: The port to listen on.
        default_template: The template for a request that names none. "" turns the default off.
        border: Draw a line around the label when a request does not say.
        job_timeout_seconds: How long a job waits for a printer before it is dropped.
        duplicate_window_seconds: How long an identical request is refused. 0 turns the guard off.
        max_queued_jobs: How many jobs can wait at one time.
        timestamp_format: The `strftime` format of the date and time on a label.
        heartbeat_seconds: The time between pushes to the uptime monitor.
    """

    host: str = "127.0.0.1"
    port: int = 8721
    default_template: str = "time"
    border: bool = False
    job_timeout_seconds: float = 120
    duplicate_window_seconds: float = 5
    max_queued_jobs: int = 5
    timestamp_format: str = "%Y-%m-%d %H:%M:%S"
    heartbeat_seconds: float = 60


@dataclass(frozen=True)
class AgentConfig:
    """Settings for the print agent.

    Attributes:
        api_url: Where the agent finds the REST API.
        poll_seconds: The time between two requests for work.
        reconnect_seconds: The shortest time between two tries to connect to one printer.
        print_timeout_seconds: How long the agent waits for one print to end.
        heartbeat_seconds: The time between pushes to the uptime monitor.
    """

    api_url: str = "http://127.0.0.1:8721"
    poll_seconds: float = 1
    reconnect_seconds: float = 5
    print_timeout_seconds: float = 90
    heartbeat_seconds: float = 60


@dataclass(frozen=True)
class Config:
    """All settings.

    Attributes:
        api: Settings for the REST API.
        agent: Settings for the print agent.
        printers: Printer alias to `p21` device, for example `desk = "ble:<address>"`.
            The address is a MAC address on Linux and a per-machine UUID on macOS.
    """

    api: ApiConfig = field(default_factory=ApiConfig)
    agent: AgentConfig = field(default_factory=AgentConfig)
    printers: dict[str, str] = field(default_factory=dict)


def config_path() -> Path:
    """Return the config file path: `LABELS_CONFIG`, or the default in `~/.config/labels`."""
    return Path(os.environ.get(CONFIG_PATH_ENV) or DEFAULT_CONFIG_PATH).expanduser()


def read_secret(name: str) -> str:
    """Return a required secret from the environment.

    Raises:
        ConfigError: The variable is not set.
    """
    value = os.environ.get(name, "").strip()
    if not value:
        raise ConfigError(f"The environment variable {name} is not set. Set it, then start the service again.")
    return value


def load_config(path: Path) -> Config:
    """Read the config file. A missing file gives the defaults.

    Raises:
        ConfigError: The file is not valid TOML, or a table, key or value is wrong.
    """
    if not path.exists():
        return Config()
    try:
        tables = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as error:
        raise ConfigError(f"{path} is not valid TOML: {error}") from error
    unknown = set(tables) - {"api", "agent", "printers"}
    if unknown:
        raise ConfigError(f"{path}: unknown table {sorted(unknown)}. Use [api], [agent] and [printers].")
    printers = tables.get("printers", {})
    for alias, device in printers.items():
        if not isinstance(device, str):
            raise ConfigError(f'{path}: printer {alias} must be text, for example {alias} = "ble:<address>".')
    api = _read_table(ApiConfig, tables.get("api", {}), path)
    if api.default_template and api.default_template not in TEMPLATES:
        names = ", ".join(TEMPLATES)
        raise ConfigError(f'{path}: default_template "{api.default_template}" is not a template. Use one of: {names}.')
    return Config(api=api, agent=_read_table(AgentConfig, tables.get("agent", {}), path), printers=printers)


def _read_table(table_type: type[Table], values: dict[str, object], path: Path) -> Table:
    wanted_types = {item.name: _SETTING_TYPES[str(item.type)] for item in dataclasses.fields(table_type)}
    for key, value in values.items():
        if key not in wanted_types:
            raise ConfigError(f"{path}: unknown key {key}. The keys are: {', '.join(wanted_types)}.")
        wanted = wanted_types[key]
        is_number = wanted is float and isinstance(value, int | float) and not isinstance(value, bool)
        if not is_number and type(value) is not wanted:
            raise ConfigError(f"{path}: {key} must be {_TYPE_NAMES[wanted]}, not {value!r}.")
    return table_type(**values)  # pyright: ignore[reportArgumentType]
