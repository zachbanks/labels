"""The print agent: the only part that uses Bluetooth.

It keeps a connection open to each printer that is on, asks the API for work, and prints.
It runs on a machine in Bluetooth range of the printers.
"""

from __future__ import annotations

import logging
import os
import sys
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, Protocol

import httpx

from labels import heartbeat
from labels.config import (
    AGENT_HEARTBEAT_URL_ENV,
    AGENT_TOKEN_ENV,
    Config,
    ConfigError,
    config_path,
    load_config,
    read_secret,
)
from labels.core import TEMPLATES, label_source
from labels.holder import Holder

STAMP_VALUE = "datetime"
API_TIMEOUT_SECONDS = 10
log = logging.getLogger(__name__)


class Link(Protocol):
    """An open, or opening, connection to one printer. `Holder` is the real one."""

    def alive(self) -> bool:
        """Return True while the link is connected or tries to connect."""
        ...

    def ready(self) -> bool:
        """Return True when the printer can print now."""
        ...

    def print(self, source: Path, values: Mapping[str, str], timeout: float, copies: int = 1) -> str | None:
        """Send one label one time. Returns None when the printer accepted it, else the reason."""
        ...

    def close(self) -> None:
        """End the connection."""
        ...


class Agent:
    """Take jobs from the API and print them."""

    def __init__(
        self,
        config: Config,
        http: httpx.Client,
        connect: Callable[[str], Link] = Holder,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """Set up the agent.

        Args:
            config: The settings. `config.printers` maps each alias to a `p21` device.
            http: A client for the API, with the base URL and the agent token set.
            connect: Opens a link to a `p21` device. Tests replace it.
            clock: Returns the time in seconds. Tests replace it.
        """
        self.config = config
        self._http = http
        self._connect = connect
        self._clock = clock
        self._links: dict[str, Link] = {}
        self._opened_at: dict[str, float] = {}
        self._on: set[str] = set()
        self._beat: Callable[[], None] = lambda: None

    def set_heartbeat(
        self, url: str, push: Callable[[str], None] = heartbeat.push, clock: Callable[[], float] = time.monotonic
    ) -> None:
        """Push to the uptime monitor after a good API request, one time per interval."""
        last: list[float] = []

        def beat() -> None:
            if not last or clock() - last[0] >= self.config.agent.heartbeat_seconds:
                last[:] = [clock()]
                push(url)

        self._beat = beat

    def step(self) -> None:
        """Do one round: keep the connections open, ask for work, and print one job on each printer that is on.

        Raises:
            httpx.HTTPError: The API did not answer or refused the request.
        """
        on = self.printers_on()
        poll = self._http.post("/agent/poll", json={"printers": list(self.config.printers)})
        poll.raise_for_status()
        self._beat()
        if not poll.json()["waiting"]:
            return
        for alias, link in on.items():
            claim = self._http.post("/agent/claim", json={"printer": alias})
            claim.raise_for_status()
            if claim.status_code == httpx.codes.NO_CONTENT:
                continue
            job = claim.json()
            error = self.print_job(job, link)
            log.info("Job %s on %s: %s", job["id"], alias, error or "printed")
            self._http.post(f"/agent/jobs/{job['id']}/result", json={"error": error}).raise_for_status()

    def printers_on(self) -> dict[str, Link]:
        """Return alias to link for each printer that can print now.

        A link that is missing or lost is opened again, so a printer connects when it comes on,
        before a job needs it.
        """
        for alias, device in self.config.printers.items():
            link = self._links.get(alias)
            if link is not None and link.alive():
                continue
            if (
                alias in self._opened_at
                and self._clock() - self._opened_at[alias] < self.config.agent.reconnect_seconds
            ):
                continue
            if link is not None:
                link.close()
            self._opened_at[alias] = self._clock()
            try:
                self._links[alias] = self._connect(device)
            except OSError as error:
                log.warning("The agent could not start the connection to %s: %s", alias, error)
        on = {alias: link for alias, link in self._links.items() if link.ready()}
        for alias in on.keys() - self._on:
            log.info("Printer %s: connected", alias)
        for alias in self._on - on.keys():
            log.info("Printer %s: connection lost", alias)
        self._on = set(on)
        return on

    def print_job(self, job: dict[str, Any], link: Link) -> str | None:
        """Print one job one time. Returns None when the printer accepted it, else the reason.

        A print is never sent again: a second send can waste a label.
        """
        values = {**job["values"], STAMP_VALUE: job["stamp"]}
        source = label_source(TEMPLATES[job["template"]], job.get("border", False))
        return link.print(source, values, self.config.agent.print_timeout_seconds, job.get("copies", 1))

    def close(self) -> None:
        """End every connection."""
        for link in self._links.values():
            link.close()


def main() -> None:
    """Run the agent until it is stopped."""
    logging.basicConfig(level=logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)  # one line per poll would fill the log
    try:
        config = load_config(config_path())
        headers = {"Authorization": f"Bearer {read_secret(AGENT_TOKEN_ENV)}"}
        http = httpx.Client(base_url=config.agent.api_url, headers=headers, timeout=API_TIMEOUT_SECONDS)
        agent = Agent(config, http)
        heartbeat_url = os.environ.get(AGENT_HEARTBEAT_URL_ENV)
        if heartbeat_url:
            agent.set_heartbeat(heartbeat_url)
        log.info("Printers: %s. API: %s", ", ".join(config.printers) or "none", config.agent.api_url)
        try:
            while True:
                try:
                    agent.step()
                except httpx.HTTPError as error:
                    log.warning("The API request failed: %s", error)
                time.sleep(config.agent.poll_seconds)
        finally:
            agent.close()
    except ConfigError as error:
        sys.exit(f"labels: {error}")


if __name__ == "__main__":
    main()
