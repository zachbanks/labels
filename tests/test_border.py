"""The optional border: a line around the label, with the template content moved inside it."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from labels import cli, core
from labels.api import create_app
from labels.config import ApiConfig, Config, load_config
from labels.jobs import DuplicateJobError, JobQueue

CLIENT = {"Authorization": "Bearer client-secret"}
LABEL_WIDTH, LABEL_HEIGHT = 284, 96


def elements_of(path: Path) -> list[dict[str, object]]:
    return json.loads(path.read_text(encoding="utf-8"))["elements"]


def test_no_border_uses_the_template_file_as_it_is() -> None:
    assert core.label_source(core.TEMPLATES["hb"], border=False) == core.TEMPLATES["hb"].path


@pytest.mark.parametrize("name", list(core.TEMPLATES))
def test_a_border_adds_one_frame_and_keeps_every_element_inside_it(name: str) -> None:
    template = core.TEMPLATES[name]

    frame, *content = elements_of(core.label_source(template, border=True))

    assert frame["type"] == "rect"
    assert frame["x"] >= 0 and frame["x"] + frame["w"] <= LABEL_WIDTH  # pyright: ignore[reportOperatorIssue]
    assert frame["y"] >= 0 and frame["y"] + frame["h"] <= LABEL_HEIGHT  # pyright: ignore[reportOperatorIssue]
    assert [element["text"] for element in content] == [element["text"] for element in elements_of(template.path)]
    inside = frame["stroke"]
    for element in content:
        assert element["x"] >= frame["x"] + inside  # pyright: ignore[reportOperatorIssue]
        assert element["y"] >= frame["y"] + inside  # pyright: ignore[reportOperatorIssue]
        assert element["x"] + element["w"] <= frame["x"] + frame["w"] - inside  # pyright: ignore[reportOperatorIssue]
        assert element["y"] + element["h"] <= frame["y"] + frame["h"] - inside  # pyright: ignore[reportOperatorIssue]


def printed_file(arguments: list[str]) -> Path:
    """Run `label` with a fake `p21` and return the label file that it got."""
    commands: list[list[str]] = []

    def run(command: list[str], **options: object) -> subprocess.CompletedProcess[str]:
        commands.append(command)
        return subprocess.CompletedProcess(command, 0)

    assert cli.main(arguments, run=run) == 0
    return Path(commands[0][2])


def test_the_border_option_of_the_command_prints_the_framed_label() -> None:
    assert printed_file(["text", "garage bin"]) == core.TEMPLATES["text"].path
    assert elements_of(printed_file(["text", "--border", "garage bin"]))[0]["type"] == "rect"
    assert elements_of(printed_file(["pis", "--border"]))[0]["type"] == "rect"


def make_client(**api_settings: object) -> TestClient:
    config = Config(api=ApiConfig(**api_settings))  # pyright: ignore[reportArgumentType]
    return TestClient(create_app(config, client_token="client-secret", agent_token="agent-secret"), headers=CLIENT)


@pytest.mark.parametrize(
    ("setting", "request_border", "expected"),
    [(False, None, False), (False, True, True), (True, None, True), (True, False, False)],
)
def test_a_request_border_wins_and_the_setting_is_the_default(
    setting: bool, request_border: bool | None, expected: bool
) -> None:
    body: dict[str, object] = {"template": "pis"}
    if request_border is not None:
        body["border"] = request_border

    job = make_client(border=setting).post("/print", json=body).json()

    assert job["border"] is expected


def test_the_same_label_with_and_without_a_border_is_not_a_double_tap() -> None:
    queue = JobQueue(timeout_seconds=120, duplicate_window_seconds=5, max_queued=5)
    queue.submit("pis", {}, None, "stamp")

    queue.submit("pis", {}, None, "stamp", border=True)

    with pytest.raises(DuplicateJobError):
        queue.submit("pis", {}, None, "stamp", border=True)


@pytest.mark.skipif(shutil.which("p21") is None, reason="needs the p21 command")
def test_real_p21_prints_a_framed_label_on_the_mock_printer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("P21_DEVICE", f"mock:{tmp_path}")

    assert cli.main(["hb", "--border", "000-0123", "drill bits"]) == 0
    assert len(list(tmp_path.glob("*.png"))) == 1


def test_the_border_setting_is_read_from_the_config_file(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text("[api]\nborder = true\n", encoding="utf-8")

    assert load_config(path).api.border is True
    assert Config().api.border is False
