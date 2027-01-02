"""The REST API: clients queue labels, and the print agent takes them."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import secrets
import sys
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from datetime import datetime

import uvicorn
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request, Response, status
from pydantic import BaseModel, Field

from labels import heartbeat
from labels.config import (
    AGENT_TOKEN_ENV,
    API_HEARTBEAT_URL_ENV,
    CLIENT_TOKEN_ENV,
    Config,
    ConfigError,
    config_path,
    load_config,
    read_secret,
)
from labels.core import TEMPLATES, LabelError, clean_values
from labels.jobs import DuplicateJobError, Job, JobQueue, QueueFullError

TOKEN_PREFIX = "Bearer "
MAX_COPIES = 10  # One request cannot empty a roll by mistake.


class PrintRequest(BaseModel):
    """A request for one label.

    Attributes:
        template: The template name. None uses the default template.
        values: The template values, for example `{"text": "drill bits", "id": "000-0123"}`.
        printer: The printer alias. None prints on the first printer that is on.
        raw: Keep the text as typed (no Title Case).
        caps: Print the text in capital letters.
        border: Draw a line around the label. None uses the `border` setting.
        copies: How many labels to print.
    """

    template: str | None = None
    values: dict[str, str] = Field(default_factory=dict)
    printer: str | None = None
    raw: bool = False
    caps: bool = False
    border: bool | None = None
    copies: int = Field(default=1, ge=1, le=MAX_COPIES)


class ReprintRequest(BaseModel):
    """The body of `POST /reprint`. The body is optional.

    Attributes:
        copies: How many labels to print.
    """

    copies: int = Field(default=1, ge=1, le=MAX_COPIES)


class AgentPoll(BaseModel):
    """The printer aliases that an agent serves."""

    printers: list[str]


class AgentClaim(BaseModel):
    """A printer that is on and can take a job."""

    printer: str


class PrintResult(BaseModel):
    """The result of one print. `error` is None when the printer accepted the label."""

    error: str | None = None


def require_token(expected: str) -> Callable[[Request], None]:
    """Build the check for `Authorization: Bearer <token>`."""

    def check(request: Request) -> None:
        given = request.headers.get("Authorization", "")
        if not secrets.compare_digest(given.encode(), (TOKEN_PREFIX + expected).encode()):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Send the header Authorization: Bearer <token>.")

    return check


@dataclass
class AgentState:
    """What the API knows about the print agent.

    Attributes:
        printers: The printer aliases from the last poll.
        seen_at: The monotonic time of the last poll. None before the first poll.
    """

    printers: list[str] = field(default_factory=list)
    seen_at: float | None = None


def create_app(
    config: Config,
    client_token: str,
    agent_token: str,
    heartbeat_url: str | None = None,
    now: Callable[[], datetime] = datetime.now,
) -> FastAPI:
    """Build the API.

    Args:
        config: The settings.
        client_token: The secret that clients send.
        agent_token: The secret that the print agent sends.
        heartbeat_url: The uptime monitor push URL. None turns the heartbeat off.
        now: Returns the local time. Tests replace it.
    """

    @contextlib.asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        task = asyncio.create_task(_beat(heartbeat_url, config.api.heartbeat_seconds)) if heartbeat_url else None
        yield
        if task:
            task.cancel()

    app = FastAPI(title="labels", lifespan=lifespan)
    queue = JobQueue(config.api.job_timeout_seconds, config.api.duplicate_window_seconds, config.api.max_queued_jobs)
    agent = AgentState()

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(_client_routes(config, queue, agent, now), dependencies=[Depends(require_token(client_token))])
    app.include_router(_agent_routes(queue, agent), dependencies=[Depends(require_token(agent_token))])
    return app


def _queue_label(
    request: PrintRequest, config: Config, queue: JobQueue, agent: AgentState, now: Callable[[], datetime]
) -> Job:
    """Check a print request and put it in the queue.

    Raises:
        HTTPException: The request is wrong (400), a duplicate (409), or the queue is full (429).
    """
    name = request.template or config.api.default_template
    if not name:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Give a template. No default template is set.")
    if name not in TEMPLATES:
        known = ", ".join(TEMPLATES)
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"No template is named {name}. Use one of: {known}.")
    if request.printer and request.printer not in agent.printers:
        known = ", ".join(agent.printers) or "none (the print agent has not connected)"
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"No printer is named {request.printer}. Known: {known}.")
    try:
        values = clean_values(TEMPLATES[name], request.values, raw=request.raw, caps=request.caps)
        border = config.api.border if request.border is None else request.border
        stamp = now().strftime(config.api.timestamp_format)
    except LabelError as error:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(error)) from error
    return _queued(lambda: queue.submit(name, values, request.printer, stamp, border=border, copies=request.copies))


def _queued(submit: Callable[[], Job]) -> Job:
    """Put a checked label in the queue with `submit`.

    Raises:
        HTTPException: The label is a duplicate (409), or the queue is full (429).
    """
    try:
        return submit()
    except DuplicateJobError as error:
        detail = "The same label was requested a moment ago. It is not queued again."
        raise HTTPException(status.HTTP_409_CONFLICT, detail) from error
    except QueueFullError as error:
        detail = "Too many labels wait for a printer. Turn a printer on, or try again later."
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, detail) from error


def _client_routes(config: Config, queue: JobQueue, agent: AgentState, now: Callable[[], datetime]) -> APIRouter:
    router = APIRouter()

    @router.get("/templates")
    def templates() -> dict[str, object]:
        listed = [{"name": t.name, "summary": t.summary, "fields": list(t.fields)} for t in TEMPLATES.values()]
        return {"default": config.api.default_template or None, "templates": listed}

    @router.get("/printers")
    def printers() -> dict[str, object]:
        seen = None if agent.seen_at is None else round(time.monotonic() - agent.seen_at, 1)
        return {"printers": agent.printers, "agent_seen_seconds_ago": seen}

    @router.post("/print", status_code=status.HTTP_202_ACCEPTED)
    def print_label(request: PrintRequest) -> dict[str, object]:
        return _queue_label(request, config, queue, agent, now).as_dict()

    @router.post("/reprint", status_code=status.HTTP_202_ACCEPTED)
    def reprint(request: ReprintRequest | None = None) -> dict[str, object]:
        last = queue.last()
        if last is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "No label to print again. The service forgets on a restart.")
        copies = request.copies if request else 1
        # The same stamp: the copy shows the time of the first request, not the time of the reprint.
        copy = _queued(
            lambda: queue.submit(
                last.template, last.values, last.printer, last.stamp, border=last.border, copies=copies
            )
        )
        return copy.as_dict()

    @router.get("/jobs/{job_id}")
    def job_status(job_id: str) -> dict[str, object]:
        job = queue.get(job_id)
        if job is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "No job has this id. Old jobs are forgotten.")
        return job.as_dict()

    return router


def _agent_routes(queue: JobQueue, agent: AgentState) -> APIRouter:
    router = APIRouter(prefix="/agent")

    @router.post("/poll")
    def poll(report: AgentPoll) -> dict[str, bool]:
        agent.printers = report.printers
        agent.seen_at = time.monotonic()
        return {"waiting": queue.has_waiting(report.printers)}

    @router.post("/claim", response_model=None)
    def claim(request: AgentClaim) -> Response | dict[str, object]:
        job = queue.claim(request.printer)
        return job.as_dict() if job else Response(status_code=status.HTTP_204_NO_CONTENT)

    @router.post("/jobs/{job_id}/result")
    def result(job_id: str, outcome: PrintResult) -> dict[str, object]:
        job = queue.finish(job_id, outcome.error)
        if job is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "No job has this id.")
        return job.as_dict()

    return router


async def _beat(url: str, interval_seconds: float) -> None:
    while True:
        await asyncio.to_thread(heartbeat.push, url)
        await asyncio.sleep(interval_seconds)


def main() -> None:
    """Run the API with the config file and the secrets from the environment."""
    logging.basicConfig(level=logging.INFO)
    try:
        config = load_config(config_path())
        app = create_app(
            config,
            client_token=read_secret(CLIENT_TOKEN_ENV),
            agent_token=read_secret(AGENT_TOKEN_ENV),
            heartbeat_url=os.environ.get(API_HEARTBEAT_URL_ENV) or None,
        )
        uvicorn.run(app, host=config.api.host, port=config.api.port)
    except ConfigError as error:
        sys.exit(f"labels: {error}")


if __name__ == "__main__":
    main()
