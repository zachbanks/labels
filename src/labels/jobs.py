"""The print queue. Jobs live in memory and wait a short time for a printer."""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass
from enum import StrEnum

DEFAULT_HISTORY = 100


class JobStatus(StrEnum):
    """Where a job is in its life."""

    QUEUED = "queued"
    PRINTING = "printing"
    PRINTED = "printed"
    FAILED = "failed"
    EXPIRED = "expired"


class DuplicateJobError(Exception):
    """The same request came twice in a short time."""


class QueueFullError(Exception):
    """Too many jobs wait for a printer."""


@dataclass
class Job:
    """One label to print.

    Attributes:
        id: The name that clients use to ask for the status.
        template: The template name.
        values: The cleaned template values.
        printer: The printer alias. None means the first printer that is on.
            After a claim, it is the printer that took the job.
        stamp: The date and time of the request, as it prints on the label.
        created_at: The queue clock time of the request, in seconds.
        status: Where the job is in its life.
        error: Why the job failed. None when it did not fail.
        border: Draw a line around the label.
        copies: How many labels to print.
    """

    id: str
    template: str
    values: dict[str, str]
    printer: str | None
    stamp: str
    created_at: float
    status: JobStatus = JobStatus.QUEUED
    error: str | None = None
    border: bool = False
    copies: int = 1

    def as_dict(self) -> dict[str, object]:
        """Return the job as clients and the agent see it."""
        return {
            "id": self.id,
            "template": self.template,
            "values": self.values,
            "printer": self.printer,
            "stamp": self.stamp,
            "status": self.status.value,
            "error": self.error,
            "border": self.border,
            "copies": self.copies,
        }


class JobQueue:
    """Hold jobs until a printer takes them. A job that waits too long expires and never prints."""

    def __init__(
        self,
        timeout_seconds: float,
        duplicate_window_seconds: float,
        max_queued: int,
        clock: Callable[[], float] = time.monotonic,
        history: int = DEFAULT_HISTORY,
    ) -> None:
        """Set the limits.

        Args:
            timeout_seconds: How long a job waits for a printer.
            duplicate_window_seconds: How long an identical request is refused. 0 turns the guard off.
            max_queued: How many jobs can wait at one time.
            clock: Returns the time in seconds. Tests replace it.
            history: How many jobs to remember for status requests.
        """
        self._timeout = timeout_seconds
        self._duplicate_window = duplicate_window_seconds
        self._max_queued = max_queued
        self._clock = clock
        self._history = history
        self._jobs: dict[str, Job] = {}

    def submit(
        self,
        template: str,
        values: Mapping[str, str],
        printer: str | None,
        stamp: str,
        *,
        border: bool = False,
        copies: int = 1,
    ) -> Job:
        """Add a job.

        Raises:
            DuplicateJobError: An identical job came in the duplicate window.
            QueueFullError: The queue holds the maximum number of waiting jobs.
        """
        now = self._clock()
        self._expire(now)
        request = (template, dict(values), printer, border, copies)
        for job in self._jobs.values():
            is_recent = now - job.created_at < self._duplicate_window
            if is_recent and (job.template, job.values, job.printer, job.border, job.copies) == request:
                raise DuplicateJobError
        if len(self._queued()) >= self._max_queued:
            raise QueueFullError
        job = Job(uuid.uuid4().hex, template, dict(values), printer, stamp, now, border=border, copies=copies)
        self._jobs[job.id] = job
        while len(self._jobs) > self._history:
            del self._jobs[next(iter(self._jobs))]
        return job

    def last(self) -> Job | None:
        """Return the newest job, or None when no job is remembered."""
        return next(reversed(self._jobs.values()), None)

    def has_waiting(self, printers: Collection[str]) -> bool:
        """Return True when a job waits that one of these printers can take."""
        self._expire(self._clock())
        return any(job.printer is None or job.printer in printers for job in self._queued())

    def claim(self, printer: str) -> Job | None:
        """Give the oldest waiting job to this printer, or None when no job is for it."""
        self._expire(self._clock())
        for job in self._queued():
            if job.printer in (None, printer):
                job.printer = printer
                job.status = JobStatus.PRINTING
                return job
        return None

    def finish(self, job_id: str, error: str | None) -> Job | None:
        """Record the result of a print. Returns None for an unknown job."""
        job = self._jobs.get(job_id)
        if job is not None:
            job.status = JobStatus.FAILED if error else JobStatus.PRINTED
            job.error = error
        return job

    def get(self, job_id: str) -> Job | None:
        """Return the job, or None when it is unknown or forgotten."""
        self._expire(self._clock())
        return self._jobs.get(job_id)

    def _queued(self) -> list[Job]:
        return [job for job in self._jobs.values() if job.status is JobStatus.QUEUED]

    def _expire(self, now: float) -> None:
        for job in self._queued():
            if now - job.created_at > self._timeout:
                job.status = JobStatus.EXPIRED
                job.error = "No printer came on in time. The label did not print."
