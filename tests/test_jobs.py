"""The job queue: waiting, expiry, and the guards against wasted labels."""

import pytest

from labels.jobs import DuplicateJobError, JobQueue, JobStatus, QueueFullError


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def queue(clock: Clock) -> JobQueue:
    return JobQueue(timeout_seconds=120, duplicate_window_seconds=5, max_queued=2, clock=clock)


def test_a_claimed_job_goes_to_the_printer_that_claimed_it(queue: JobQueue) -> None:
    job = queue.submit("pis", {}, None, "2027-01-01 10:00:00")

    claimed = queue.claim("desk")

    assert claimed is job
    assert (job.status, job.printer) == (JobStatus.PRINTING, "desk")
    assert queue.claim("desk") is None


def test_a_job_for_a_named_printer_waits_for_that_printer(queue: JobQueue) -> None:
    job = queue.submit("pis", {}, "shop", "stamp")

    assert not queue.has_waiting(["desk"])
    assert queue.claim("desk") is None
    assert queue.has_waiting(["desk", "shop"])
    assert queue.claim("shop") is job


def test_a_job_that_waited_too_long_never_prints(queue: JobQueue, clock: Clock) -> None:
    job = queue.submit("pis", {}, None, "stamp")
    clock.now += 121

    assert not queue.has_waiting(["desk"])
    assert queue.claim("desk") is None
    assert job.status is JobStatus.EXPIRED


def test_the_same_request_twice_in_a_short_time_is_refused(queue: JobQueue, clock: Clock) -> None:
    queue.submit("text", {"text": "Bin"}, None, "stamp")

    with pytest.raises(DuplicateJobError):
        queue.submit("text", {"text": "Bin"}, None, "later stamp")

    queue.submit("text", {"text": "Other"}, None, "stamp")
    clock.now += 6
    queue.claim("desk")
    queue.claim("desk")
    queue.submit("text", {"text": "Bin"}, None, "stamp")


def test_a_full_queue_refuses_a_new_job(queue: JobQueue) -> None:
    queue.submit("text", {"text": "One"}, None, "stamp")
    queue.submit("text", {"text": "Two"}, None, "stamp")

    with pytest.raises(QueueFullError):
        queue.submit("text", {"text": "Three"}, None, "stamp")


def test_finish_records_the_result(queue: JobQueue) -> None:
    printed = queue.submit("pis", {}, None, "stamp")
    queue.claim("desk")
    failed = queue.submit("time", {}, None, "stamp")
    queue.claim("desk")

    queue.finish(printed.id, None)
    queue.finish(failed.id, "The printer is not ready.")

    assert printed.status is JobStatus.PRINTED
    assert (failed.status, failed.error) == (JobStatus.FAILED, "The printer is not ready.")
    assert queue.get(printed.id) is printed
    assert queue.get("nope") is None
    assert queue.finish("nope", None) is None


def test_old_jobs_are_forgotten(clock: Clock) -> None:
    queue = JobQueue(timeout_seconds=120, duplicate_window_seconds=0, max_queued=5, clock=clock, history=3)
    first = queue.submit("pis", {}, None, "stamp")
    queue.claim("desk")
    for _ in range(3):
        queue.submit("pis", {}, None, "stamp")
        queue.claim("desk")

    assert queue.get(first.id) is None
