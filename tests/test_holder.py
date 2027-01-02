"""The holder: one `p21 hold` process with an open connection to one printer."""

import io
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from labels import core
from labels.holder import Holder

CONNECTED: dict[str, object] = {"ok": True, "event": "connected"}
TEMPLATE = Path("label.p21.json")


class FakeProcess:
    """Stand in for the `p21 hold` process: it writes these lines, then ends."""

    def __init__(self, *answers: dict[str, object], exit_code: int | None = 0) -> None:
        self.stdin = io.StringIO()
        self.stdout: io.TextIOBase = io.StringIO("".join(json.dumps(answer) + "\n" for answer in answers))
        self.exit_code = exit_code
        self.terminated = False

    def poll(self) -> int | None:
        return self.exit_code

    def terminate(self) -> None:
        self.terminated = True


def holder_for(process: FakeProcess) -> Holder:
    return Holder("ble:AAAA", popen=lambda *args, **options: process)  # pyright: ignore[reportArgumentType]


def test_a_print_sends_the_template_and_values_and_returns_no_error() -> None:
    process = FakeProcess(CONNECTED, {"ok": True})

    error = holder_for(process).print(TEMPLATE, {"text": "Drill Bits"}, timeout=1)

    assert error is None
    assert json.loads(process.stdin.getvalue()) == {
        "source": "label.p21.json",
        "values": {"text": "Drill Bits"},
        "copies": 1,
    }


@pytest.mark.parametrize(
    ("answer", "word"),
    [
        ({"ok": False, "error": "not_ready", "message": "x"}, "not ready"),
        ({"ok": False, "error": "connection", "message": "x"}, "connect"),
        ({"ok": False, "event": "disconnected", "message": "x"}, "connect"),
        ({"ok": False, "error": "label", "message": "bad element"}, "bad element"),
        ({"ok": False, "error": None, "uncertain": [1]}, "may not have printed"),
    ],
)
def test_a_print_that_the_printer_refused_returns_the_reason(answer: dict[str, object], word: str) -> None:
    error = holder_for(FakeProcess(CONNECTED, answer)).print(TEMPLATE, {}, timeout=1)

    assert error is not None
    assert word in error


def test_a_process_that_ends_without_an_answer_is_reported_as_unclear() -> None:
    error = holder_for(FakeProcess(CONNECTED)).print(TEMPLATE, {}, timeout=1)

    assert error is not None
    assert "may have printed" in error


def test_no_answer_in_time_is_reported_as_unclear_and_ends_the_process() -> None:
    read_end, write_end = os.pipe()
    process = FakeProcess(exit_code=None)
    process.stdout = os.fdopen(read_end)  # nothing comes, and the pipe stays open

    error = holder_for(process).print(TEMPLATE, {}, timeout=0.01)

    os.close(write_end)
    assert error is not None
    assert "may have printed" in error
    assert process.terminated


def test_ready_is_true_after_the_printer_connected_and_false_after_the_process_ended() -> None:
    connecting = holder_for(FakeProcess(exit_code=None))
    ended = holder_for(FakeProcess(CONNECTED, exit_code=4))
    ended.print(TEMPLATE, {}, timeout=1)  # reads to the end of the output

    assert (connecting.alive(), connecting.ready()) == (True, False)
    assert (ended.alive(), ended.ready()) == (False, False)


def test_a_process_that_cannot_take_the_job_is_reported_as_not_connected() -> None:
    process = FakeProcess(exit_code=4)
    process.stdin.close()

    error = holder_for(process).print(TEMPLATE, {}, timeout=1)

    assert error is not None
    assert "connect" in error


HOLD_INSTALLED = bool(shutil.which("p21")) and (
    subprocess.run(["p21", "hold", "--help"], capture_output=True, check=False).returncode == 0
)


@pytest.mark.skipif(not HOLD_INSTALLED, reason="needs a p21 command that has `hold`")
def test_real_p21_hold_prints_two_labels_on_one_connection(tmp_path: Path) -> None:
    holder = Holder(f"mock:{tmp_path}")
    try:
        first = holder.print(core.TEMPLATES["text"].path, {"text": "One"}, timeout=30)
        second = holder.print(core.TEMPLATES["pis"].path, {"datetime": "2027-01-01 10:34:00"}, timeout=30)
        assert holder.ready()
    finally:
        holder.close()

    assert (first, second) == (None, None)
    assert len(list(tmp_path.glob("*.png"))) == 2


def test_a_print_of_several_copies_sends_the_count() -> None:
    process = FakeProcess(CONNECTED, {"ok": True})

    holder_for(process).print(TEMPLATE, {}, timeout=1, copies=4)

    assert json.loads(process.stdin.getvalue())["copies"] == 4
