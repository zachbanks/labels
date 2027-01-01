"""The print agent: the only part that uses Bluetooth.

It asks the API for work, waits for a printer to come on, and prints with `p21`.
It runs on a machine in Bluetooth range of the printers.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import time
from collections.abc import Callable
from typing import Any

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
from labels.core import TEMPLATES

P21 = "p21"
BLE_PREFIX = "ble:"
STAMP_VALUE = "datetime"
API_TIMEOUT_SECONDS = 10
SCAN_EXTRA_SECONDS = 20
P21_ERRORS = {
    3: "The printer is not ready. Check the labels, the cover and the battery.",
    4: "The agent could not connect to the printer. Close the phone app and try again.",
}
log = logging.getLogger(__name__)

Runner = Callable[..., "subprocess.CompletedProcess[str]"]


class Agent:
    """Take jobs from the API and print them."""

    def __init__(self, config: Config, http: httpx.Client, run: Runner = subprocess.run) -> None:
        """Set up the agent.

        Args:
            config: The settings. `config.printers` maps each alias to a `p21` device.
            http: A client for the API, with the base URL and the agent token set.
            run: Runs `p21`. Tests replace it.
        """
        self.config = config
        self._http = http
        self._run = run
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
        """Do one round: ask for work, and print one job on each printer that is on.

        Raises:
            httpx.HTTPError: The API did not answer or refused the request.
        """
        poll = self._http.post("/agent/poll", json={"printers": list(self.config.printers)})
        poll.raise_for_status()
        self._beat()
        if not poll.json()["waiting"]:
            return
        for alias, device in self.printers_on().items():
            claim = self._http.post("/agent/claim", json={"printer": alias})
            claim.raise_for_status()
            if claim.status_code == httpx.codes.NO_CONTENT:
                continue
            job = claim.json()
            error = self.print_job(job, device)
            log.info("Job %s on %s: %s", job["id"], alias, error or "printed")
            self._http.post(f"/agent/jobs/{job['id']}/result", json={"error": error}).raise_for_status()

    def printers_on(self) -> dict[str, str]:
        """Return alias to device for each printer that can print now.

        A Bluetooth LE printer is on when a scan sees it.
        """
        # shortcut: a device that a scan cannot see (rfcomm:, serial:, mock:) counts as on, and a job for it
        # fails if it is off. Add a check for those transports when a printer uses one.
        if not any(device.startswith(BLE_PREFIX) for device in self.config.printers.values()):
            return dict(self.config.printers)
        seconds = self.config.agent.scan_seconds
        seen: set[str] = set()
        try:
            scan = self._run(
                [P21, "scan", "--json", "--timeout", str(seconds)],
                capture_output=True, text=True, timeout=seconds + SCAN_EXTRA_SECONDS,
            )  # fmt: skip
            seen = {str(found["address"]).lower() for found in json.loads(scan.stdout)["ble"]}
        except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as error:
            log.warning("The Bluetooth scan failed: %s", error)
        return {
            alias: device
            for alias, device in self.config.printers.items()
            if not device.startswith(BLE_PREFIX) or device.removeprefix(BLE_PREFIX).lower() in seen
        }

    def print_job(self, job: dict[str, Any], device: str) -> str | None:
        """Print one job one time. Returns None when the printer accepted it, else the reason.

        A print is never sent again: a second send can waste a label.
        """
        command = [P21, "print", str(TEMPLATES[job["template"]].path), "--json", "-d", device]
        for name, value in {**job["values"], STAMP_VALUE: job["stamp"]}.items():
            command += ["--var", f"{name}={value}"]
        try:
            result = self._run(command, capture_output=True, text=True, timeout=self.config.agent.print_timeout_seconds)
        except subprocess.TimeoutExpired:
            return "The printer did not answer in time. The label may have printed. It is not sent again."
        except OSError as error:
            return f"The agent could not run `{P21}`: {error}"
        if result.returncode == 0:
            return None
        return P21_ERRORS.get(result.returncode, f"`{P21} print` failed with exit code {result.returncode}.")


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
        while True:
            try:
                agent.step()
            except httpx.HTTPError as error:
                log.warning("The API request failed: %s", error)
            time.sleep(config.agent.poll_seconds)
    except ConfigError as error:
        sys.exit(f"labels: {error}")


if __name__ == "__main__":
    main()
