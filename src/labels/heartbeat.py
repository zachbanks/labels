"""Push an "I am up" signal to an uptime monitor (Uptime Kuma push URL)."""

from __future__ import annotations

import logging

import httpx

PUSH_TIMEOUT_SECONDS = 10
log = logging.getLogger(__name__)
logging.getLogger("httpx").setLevel(logging.WARNING)  # httpx logs the URL, and the URL holds the monitor token


def push(url: str) -> None:
    """Request the push URL. A failure is logged and does not stop the service."""
    try:
        httpx.get(url, timeout=PUSH_TIMEOUT_SECONDS).raise_for_status()
    except httpx.HTTPError as error:
        # The URL holds the monitor token, so log the error type only.
        log.warning("The heartbeat push failed: %s", type(error).__name__)
