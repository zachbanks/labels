"""The print agent: it holds a connection to each printer and prints the jobs from the API."""

from collections.abc import Mapping
from datetime import datetime
from pathlib import Path

from fastapi.testclient import TestClient

from labels import core
from labels.agent import Agent
from labels.api import create_app
from labels.config import Config

CLIENT = {"Authorization": "Bearer client-secret"}
DESK = "ble:AAAA-1111"
SHOP = "ble:BBBB-2222"


class FakeLink:
    """Stand in for a `p21 hold` process."""

    def __init__(self, device: str, world: "World") -> None:
        self.device = device
        self._world = world
        self.is_alive = True
        self.closed = False

    def alive(self) -> bool:
        return self.is_alive

    def ready(self) -> bool:
        return self.is_alive and self.device in self._world.printers_on

    def print(self, source: Path, values: Mapping[str, str], timeout: float, copies: int = 1) -> str | None:
        self._world.prints.append((self.device, source, dict(values)))
        self._world.copies.append(copies)
        return self._world.print_error

    def close(self) -> None:
        self.closed = True


class World:
    """The printers that are on, the links that the agent opened, and what printed."""

    def __init__(self, printers_on: tuple[str, ...] = (), print_error: str | None = None) -> None:
        self.printers_on = printers_on
        self.print_error = print_error
        self.links: list[FakeLink] = []
        self.prints: list[tuple[str, Path, dict[str, str]]] = []
        self.copies: list[int] = []
        self.clock = 1000.0

    def connect(self, device: str) -> FakeLink:
        self.links.append(FakeLink(device, self))
        return self.links[-1]


class Service:
    """A real API, fake printer links, and an agent between them."""

    def __init__(self, world: World, printers: dict[str, str]) -> None:
        config = Config(printers=printers)
        app = create_app(
            config, client_token="client-secret", agent_token="agent-secret", now=lambda: datetime(2027, 1, 1, 10, 34)
        )
        self.api = TestClient(app)
        self.world = world
        http = TestClient(app, headers={"Authorization": "Bearer agent-secret"})
        self.agent = Agent(config, http, connect=world.connect, clock=lambda: world.clock)  # pyright: ignore[reportArgumentType]

    def request(self, **body: object) -> str:
        response = self.api.post("/print", json=body, headers=CLIENT)
        assert response.status_code == 202, response.text
        return response.json()["id"]

    def job(self, job_id: str) -> dict[str, str]:
        return self.api.get(f"/jobs/{job_id}", headers=CLIENT).json()


def make_service(**world_settings: object) -> Service:
    return Service(World(**world_settings), {"desk": DESK, "shop": SHOP})  # pyright: ignore[reportArgumentType]


def test_the_agent_connects_to_each_printer_before_a_job_comes() -> None:
    service = make_service(printers_on=(DESK,))

    service.agent.step()
    service.agent.step()

    assert [link.device for link in service.world.links] == [DESK, SHOP]
    assert service.world.prints == []


def test_a_job_prints_on_the_printer_that_is_on() -> None:
    service = make_service(printers_on=(SHOP,))
    job_id = service.request(template="hb", values={"text": "drill bits", "id": "000-0123"})

    service.agent.step()

    values = {"id": "000-0123", "text": "Drill Bits", "datetime": "2027-01-01 10:34:00"}
    assert service.world.prints == [(SHOP, core.TEMPLATES["hb"].path, values)]
    job = service.job(job_id)
    assert (job["status"], job["printer"]) == ("printed", "shop")


def test_a_job_waits_while_every_printer_is_off_then_prints_once() -> None:
    service = make_service()
    job_id = service.request(template="pis")

    service.agent.step()
    assert service.job(job_id)["status"] == "queued"
    service.world.printers_on = (DESK,)
    service.agent.step()
    service.agent.step()

    assert len(service.world.prints) == 1
    assert service.job(job_id)["status"] == "printed"


def test_a_job_for_a_named_printer_does_not_print_on_another() -> None:
    service = make_service(printers_on=(DESK,))
    service.agent.step()  # the API learns the printer names from the agent
    job_id = service.request(template="pis", printer="shop")

    service.agent.step()

    assert service.world.prints == []
    assert service.job(job_id)["status"] == "queued"


def test_a_failed_print_is_reported_and_not_sent_again() -> None:
    service = make_service(printers_on=(DESK,), print_error="The printer is not ready.")
    job_id = service.request(template="pis")

    service.agent.step()
    service.agent.step()

    job = service.job(job_id)
    assert (job["status"], job["error"]) == ("failed", "The printer is not ready.")
    assert len(service.world.prints) == 1


def test_a_lost_connection_is_opened_again_after_the_reconnect_time() -> None:
    service = make_service(printers_on=(DESK,))
    service.agent.step()
    desk = service.world.links[0]
    desk.is_alive = False

    service.agent.step()
    assert len(service.world.links) == 2  # too soon: no new link yet
    service.world.clock += service.agent.config.agent.reconnect_seconds
    service.agent.step()

    assert [link.device for link in service.world.links] == [DESK, SHOP, DESK]
    assert desk.closed


def test_close_ends_every_connection() -> None:
    service = make_service()
    service.agent.step()

    service.agent.close()

    assert [link.closed for link in service.world.links] == [True, True]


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


def test_a_job_with_copies_is_sent_to_the_printer_one_time_with_the_count() -> None:
    service = make_service(printers_on=(DESK,))
    service.request(template="pis", copies=3)
    service.request(template="time")

    service.agent.step()
    service.agent.step()

    assert service.world.copies == [3, 1]
