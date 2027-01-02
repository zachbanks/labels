"""The holder: one `p21 hold` process that keeps a connection to one printer open.

A new Bluetooth connection takes about 5 seconds. With the connection open, a label prints at once.
"""

from __future__ import annotations

import json
import logging
import queue
import subprocess
import threading
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

P21 = "p21"
NOT_READY = "The printer is not ready. Check the labels, the cover and the battery."
NOT_CONNECTED = "The agent could not connect to the printer. Close the phone app and try again."
LOST = "The agent lost the connection to the printer. The label may not have printed. It is not sent again."
UNCLEAR = "The printer did not answer in time. The label may have printed. It is not sent again."
STOPPED = "The connection to the printer ended during the print. The label may have printed. It is not sent again."
PROBLEM = "The printer reported a problem. The label may not have printed. It is not sent again."
log = logging.getLogger(__name__)

Answer = dict[str, Any]


class Holder:
    """Hold the connection to one printer and print on it.

    One thread reads the answers of the process. Call the methods from one thread only.
    """

    def __init__(self, device: str, popen: Callable[..., subprocess.Popen[str]] = subprocess.Popen) -> None:
        """Start `p21 hold`. It connects in the background: `ready` tells when the printer is on.

        Args:
            device: The `p21` device, for example `ble:<address>`.
            popen: Starts the process. Tests replace it.

        Raises:
            OSError: `p21` is not installed.
        """
        self._process = popen(
            [P21, "hold", "-d", device],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
        )  # fmt: skip
        self._answers: queue.Queue[Answer | None] = queue.Queue()
        self._connected = False
        self._ended = False
        threading.Thread(target=self._read, daemon=True, name="labels-holder").start()

    def _read(self) -> None:
        assert self._process.stdout is not None
        for line in self._process.stdout:
            try:
                self._answers.put(json.loads(line))
            except ValueError:
                log.warning("`%s hold` wrote a line that is not JSON: %s", P21, line.strip())
        self._answers.put(None)

    def _note(self, answer: Answer | None) -> None:
        if answer is None or answer.get("event") == "disconnected":
            self._ended = True
        elif answer.get("event") == "connected":
            self._connected = True

    def alive(self) -> bool:
        """Return True while the process runs: it is connected, or it tries to connect."""
        return not self._ended and self._process.poll() is None

    def ready(self) -> bool:
        """Return True when the connection to the printer is open."""
        while True:
            try:
                self._note(self._answers.get_nowait())
            except queue.Empty:
                break
        return self._connected and self.alive()

    def print(self, source: Path, values: Mapping[str, str], timeout: float, copies: int = 1) -> str | None:
        """Send one label one time. Returns None when the printer accepted it, else the reason.

        Args:
            source: The template file.
            values: The template values.
            timeout: How long to wait for the answer, in seconds.
            copies: How many labels the printer makes from this one send.
        """
        try:
            assert self._process.stdin is not None
            job = {"source": str(source), "values": dict(values), "copies": copies}
            self._process.stdin.write(json.dumps(job) + "\n")
            self._process.stdin.flush()
        except (OSError, ValueError):  # the process ended, so the job did not reach the printer
            self._ended = True
            return NOT_CONNECTED
        while True:
            try:
                answer = self._answers.get(timeout=timeout)
            except queue.Empty:
                self.close()  # a late print on this connection cannot be matched to a job
                return UNCLEAR
            self._note(answer)
            if answer is None:
                return STOPPED
            if answer.get("event") != "connected":
                return _error_of(answer)

    def close(self) -> None:
        """End the process and the connection."""
        self._ended = True
        if self._process.poll() is None:
            self._process.terminate()


def _error_of(answer: Answer) -> str | None:
    """Return why a print failed, or None when the printer accepted it."""
    if answer.get("ok"):
        return None
    kind = answer.get("error")
    if answer.get("event") == "disconnected":  # the connection ended before the job was sent
        return NOT_CONNECTED
    if kind == "connection":
        return LOST
    if kind == "not_ready":
        return NOT_READY
    if kind == "label":
        return f"`{P21}` refused the label: {answer.get('message')}"
    return PROBLEM
