"""The print agent: it takes jobs from the API and runs `p21`."""

import json
import subprocess
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from labels import core
from labels.agent import Agent
from labels.api import create_app
from labels.config import Config

CLIENT = {"Authorization": "Bearer client-secret"}
DESK = "ble:AAAA-1111"
SHOP = "ble:BBBB-2222"


class FakeP21:
    """Stand in for subprocess.run: answer `p21 scan` and record `p21 print`."""

    def __init__(self, printers_on: tuple[str, ...] = (), print_exit_code: int = 0, hangs: bool = False) -> None:
        self.printers_on = printers_on
        self.print_exit_code = print_exit_code
        self.hangs = hangs
        self.prints: list[list[str]] = []
        self.scans = 0

    def __call__(self, command: list[str], **options: object) -> subprocess.CompletedProcess[str]:
        if command[1] == "scan":
            self.scans += 1
            found = [{"address": device.removeprefix("ble:").lower()} for device in self.printers_on]
            return subprocess.CompletedProcess(command, 0, stdout=json.dumps({"ble": found}), stderr="")
        self.prints.append(command)
        if self.hangs:
            raise subprocess.TimeoutExpired(command, 1)
        return subprocess.CompletedProcess(command, self.print_exit_code, stdout="{}", stderr="")


class Service:
    """A real API, a fake `p21`, and an agent between them."""

    def __init__(self, p21: FakeP21, printers: dict[str, str]) -> None:
        config = Config(printers=printers)
        app = create_app(
            config, client_token="client-secret", agent_token="agent-secret", now=lambda: datetime(2027, 1, 1, 10, 34)
        )
        self.api = TestClient(app)
        self.p21 = p21
        http = TestClient(app, headers={"Authorization": "Bearer agent-secret"})
        self.agent = Agent(config, http, run=p21)  # pyright: ignore[reportArgumentType]

    def request(self, **body: object) -> str:
        response = self.api.post("/print", json=body, headers=CLIENT)
        assert response.status_code == 202, response.text
        return response.json()["id"]

    def job(self, job_id: str) -> dict[str, str]:
        return self.api.get(f"/jobs/{job_id}", headers=CLIENT).json()


def make_service(**p21_settings: object) -> Service:
    return Service(FakeP21(**p21_settings), {"desk": DESK, "shop": SHOP})  # pyright: ignore[reportArgumentType]


def test_no_job_means_no_scan_and_no_print() -> None:
    service = make_service(printers_on=(DESK,))

    service.agent.step()

    assert (service.p21.scans, service.p21.prints) == (0, [])


def test_a_job_prints_on_the_printer_that_is_on() -> None:
    service = make_service(printers_on=(SHOP,))
    job_id = service.request(template="hb", values={"text": "drill bits", "id": "000-0123"})

    service.agent.step()

    template = str(core.TEMPLATES["hb"].path)
    assert service.p21.prints == [
        ["p21", "print", template, "--json", "-d", SHOP, "--var", "id=000-0123", "--var", "text=Drill Bits",
         "--var", "datetime=2027-01-01 10:34:00"]
    ]  # fmt: skip
    job = service.job(job_id)
    assert (job["status"], job["printer"]) == ("printed", "shop")


def test_a_job_waits_while_every_printer_is_off_then_prints_once() -> None:
    service = make_service()
    job_id = service.request(template="pis")

    service.agent.step()
    assert service.job(job_id)["status"] == "queued"
    service.p21.printers_on = (DESK,)
    service.agent.step()
    service.agent.step()

    assert len(service.p21.prints) == 1
    assert service.job(job_id)["status"] == "printed"


def test_a_job_for_a_named_printer_does_not_print_on_another() -> None:
    service = make_service(printers_on=(DESK,))
    service.agent.step()  # the API learns the printer names from the agent
    job_id = service.request(template="pis", printer="shop")

    service.agent.step()

    assert service.p21.prints == []
    assert service.job(job_id)["status"] == "queued"


@pytest.mark.parametrize(("exit_code", "word"), [(3, "not ready"), (4, "connect"), (9, "exit code 9")])
def test_a_failed_print_is_reported_and_not_sent_again(exit_code: int, word: str) -> None:
    service = make_service(printers_on=(DESK,), print_exit_code=exit_code)
    job_id = service.request(template="pis")

    service.agent.step()
    service.agent.step()

    job = service.job(job_id)
    assert job["status"] == "failed"
    assert word in job["error"]
    assert len(service.p21.prints) == 1


def test_a_print_with_no_answer_is_reported_as_unclear_and_not_sent_again() -> None:
    service = make_service(printers_on=(DESK,), hangs=True)
    job_id = service.request(template="pis")

    service.agent.step()
    service.agent.step()

    assert "may have printed" in service.job(job_id)["error"]
    assert len(service.p21.prints) == 1


def test_an_address_that_a_scan_cannot_find_counts_as_on() -> None:
    service = Service(FakeP21(), {"test": "mock:"})
    job_id = service.request(template="pis")

    service.agent.step()

    assert service.job(job_id)["status"] == "printed"
    assert service.p21.scans == 0


def test_the_heartbeat_goes_out_once_per_interval() -> None:
    service = make_service()
    pushes: list[str] = []
    clock = [100.0]
    service.agent.set_heartbeat("https://kuma.example/push/abc", pushes.append, clock=lambda: clock[0])

    service.agent.step()
    service.agent.step()
    clock[0] += service.agent.config.agent.heartbeat_seconds + 1
    service.agent.step()

    assert pushes == ["https://kuma.example/push/abc"] * 2
