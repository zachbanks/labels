"""The REST API."""

from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from labels.api import create_app
from labels.config import ApiConfig, Config
from labels.core import TEMPLATES

CLIENT = {"Authorization": "Bearer client-secret"}
AGENT = {"Authorization": "Bearer agent-secret"}
PRESSED_AT = datetime(2027, 1, 1, 10, 34, 23)


def make_client(**api_settings: object) -> TestClient:
    config = Config(api=ApiConfig(**api_settings))  # pyright: ignore[reportArgumentType]
    app = create_app(config, client_token="client-secret", agent_token="agent-secret", now=lambda: PRESSED_AT)
    return TestClient(app)


@pytest.fixture
def client() -> TestClient:
    return make_client()


def test_health_needs_no_token(client: TestClient) -> None:
    assert client.get("/health").json() == {"status": "ok"}


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer wrong"}, AGENT])
def test_print_needs_the_client_token(client: TestClient, headers: dict[str, str]) -> None:
    assert client.post("/print", json={"template": "pis"}, headers=headers).status_code == 401


def test_agent_routes_refuse_the_client_token(client: TestClient) -> None:
    assert client.post("/agent/poll", json={"printers": []}, headers=CLIENT).status_code == 401


def test_templates_lists_each_template_and_the_default(client: TestClient) -> None:
    body = client.get("/templates", headers=CLIENT).json()

    assert body["default"] == "time"
    fields = {template["name"]: template["fields"] for template in body["templates"]}
    assert fields["hb"] == ["id", "text"]
    assert set(fields) == set(TEMPLATES)


def test_print_queues_a_clean_job_with_the_time_of_the_request(client: TestClient) -> None:
    response = client.post(
        "/print", json={"template": "hb", "values": {"text": "drill bits", "id": "#000-0123"}}, headers=CLIENT
    )

    job = response.json()
    assert response.status_code == 202
    assert job["status"] == "queued"
    assert job["values"] == {"id": "000-0123", "text": "Drill Bits"}
    assert job["stamp"] == "2027-01-01 10:34:23"
    assert client.get(f"/jobs/{job['id']}", headers=CLIENT).json() == job


def test_print_without_a_template_uses_the_default(client: TestClient) -> None:
    assert client.post("/print", json={}, headers=CLIENT).json()["template"] == "time"


def test_print_without_a_template_is_refused_when_the_default_is_off() -> None:
    response = make_client(default_template="").post("/print", json={}, headers=CLIENT)

    assert response.status_code == 400
    assert "template" in response.json()["detail"]


@pytest.mark.parametrize(
    ("body", "status", "word"),
    [
        ({"template": "nope"}, 400, "nope"),
        ({"template": "text", "values": {"text": " "}}, 400, "empty"),
        ({"template": "pis", "printer": "attic"}, 400, "attic"),
    ],
)
def test_a_bad_request_is_refused_with_the_reason(
    client: TestClient, body: dict[str, object], status: int, word: str
) -> None:
    response = client.post("/print", json=body, headers=CLIENT)

    assert response.status_code == status
    assert word in response.json()["detail"]


def test_a_double_tap_is_refused(client: TestClient) -> None:
    client.post("/print", json={"template": "pis"}, headers=CLIENT)

    assert client.post("/print", json={"template": "pis"}, headers=CLIENT).status_code == 409


def test_a_full_queue_is_refused() -> None:
    client = make_client(max_queued_jobs=1)
    client.post("/print", json={"template": "pis"}, headers=CLIENT)

    assert client.post("/print", json={"template": "time"}, headers=CLIENT).status_code == 429


def test_an_unknown_job_is_not_found(client: TestClient) -> None:
    assert client.get("/jobs/nope", headers=CLIENT).status_code == 404


def test_the_agent_reports_printers_claims_a_job_and_reports_the_result(client: TestClient) -> None:
    assert client.get("/printers", headers=CLIENT).json() == {"printers": [], "agent_seen_seconds_ago": None}
    assert client.post("/agent/poll", json={"printers": ["desk"]}, headers=AGENT).json() == {"waiting": False}
    job_id = client.post("/print", json={"template": "pis", "printer": "desk"}, headers=CLIENT).json()["id"]

    assert client.post("/agent/poll", json={"printers": ["desk"]}, headers=AGENT).json() == {"waiting": True}
    claimed = client.post("/agent/claim", json={"printer": "desk"}, headers=AGENT)
    assert claimed.json()["id"] == job_id
    assert client.post("/agent/claim", json={"printer": "desk"}, headers=AGENT).status_code == 204
    client.post(f"/agent/jobs/{job_id}/result", json={"error": None}, headers=AGENT)

    job = client.get(f"/jobs/{job_id}", headers=CLIENT).json()
    assert (job["status"], job["printer"]) == ("printed", "desk")
    printers = client.get("/printers", headers=CLIENT).json()
    assert printers["printers"] == ["desk"]
    assert printers["agent_seen_seconds_ago"] is not None


def test_caps_in_a_request_queues_the_text_in_capital_letters(client: TestClient) -> None:
    body = {"template": "text", "values": {"text": "drill bits"}, "caps": True}

    job = client.post("/print", json=body, headers=CLIENT).json()

    assert job["values"] == {"text": "DRILL BITS"}


def test_reprint_queues_a_copy_of_the_last_label_with_its_first_time_stamp() -> None:
    times = iter([PRESSED_AT, datetime(2027, 1, 1, 10, 40, 0)])
    config = Config(api=ApiConfig(duplicate_window_seconds=0))
    app = create_app(config, client_token="client-secret", agent_token="agent-secret", now=lambda: next(times))
    client = TestClient(app, headers=CLIENT)
    client.post("/print", json={"template": "pis"})
    body = {"template": "dated", "values": {"text": "drill bits"}, "caps": True, "border": True}
    first = client.post("/print", json=body).json()

    response = client.post("/reprint")

    copy = response.json()
    assert response.status_code == 202
    assert copy["id"] != first["id"]
    assert copy["status"] == "queued"
    for key in ("template", "values", "stamp", "border"):
        assert copy[key] == first[key], key


def test_reprint_prints_one_copy_unless_it_asks_for_more(client: TestClient) -> None:
    config = Config(api=ApiConfig(duplicate_window_seconds=0))
    app = create_app(config, client_token="client-secret", agent_token="agent-secret", now=lambda: PRESSED_AT)
    client = TestClient(app, headers=CLIENT)
    client.post("/print", json={"template": "pis", "copies": 5})

    assert client.post("/reprint").json()["copies"] == 1
    assert client.post("/reprint", json={"copies": 2}).json()["copies"] == 2


def test_reprint_is_refused_when_no_label_was_printed(client: TestClient) -> None:
    response = client.post("/reprint", headers=CLIENT)

    assert response.status_code == 404
    assert "No label" in response.json()["detail"]


def test_a_double_tap_on_reprint_is_refused(client: TestClient) -> None:
    client.post("/print", json={"template": "pis"}, headers=CLIENT)

    assert client.post("/reprint", headers=CLIENT).status_code == 409


def test_reprint_needs_the_client_token(client: TestClient) -> None:
    assert client.post("/reprint").status_code == 401


def test_print_queues_the_number_of_copies(client: TestClient) -> None:
    assert client.post("/print", json={"template": "pis"}, headers=CLIENT).json()["copies"] == 1
    assert client.post("/print", json={"template": "pis", "copies": 3}, headers=CLIENT).json()["copies"] == 3


@pytest.mark.parametrize("copies", [0, -1, 11, "many"])
def test_a_wrong_number_of_copies_is_refused(client: TestClient, copies: object) -> None:
    response = client.post("/print", json={"template": "pis", "copies": copies}, headers=CLIENT)

    assert response.status_code == 422
