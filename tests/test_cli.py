"""The `label` command: what it sends to `p21`."""

import json
import shutil
import subprocess

import pytest

from labels import cli

P21_INSTALLED = shutil.which("p21") is not None


class FakeRunner:
    """Stand in for subprocess.run and record each command."""

    def __init__(self, print_exit_code: int = 0, installed: bool = True) -> None:
        self.print_exit_code = print_exit_code
        self.installed = installed
        self.commands: list[list[str]] = []

    def __call__(self, command: list[str], **options: object) -> subprocess.CompletedProcess[str]:
        self.commands.append(list(command))
        if not self.installed:
            raise FileNotFoundError(command[0])
        return subprocess.CompletedProcess(command, self.print_exit_code)

    @property
    def print_command(self) -> list[str]:
        """Return the one `p21` command that ran."""
        (command,) = self.commands
        return command

    def printed_values(self) -> dict[str, str]:
        """Return the template values passed with --var."""
        command = self.print_command
        values = [command[index + 1] for index, word in enumerate(command) if word == "--var"]
        return dict(value.split("=", 1) for value in values)


def test_text_label_is_title_cased_and_printed_with_the_text_template() -> None:
    runner = FakeRunner()

    exit_code = cli.main(["text", "garage", "bin", "4"], run=runner)

    assert exit_code == 0
    assert runner.print_command[:3] == ["p21", "print", str(cli.TEMPLATE_DIR / "text.p21.json")]
    assert runner.printed_values() == {"text": "Garage Bin 4"}


def test_raw_keeps_the_text_as_typed() -> None:
    runner = FakeRunner()

    cli.main(["text", "--raw", "eBay returns"], run=runner)

    assert runner.printed_values() == {"text": "eBay returns"}


def test_backslash_n_starts_a_new_line() -> None:
    runner = FakeRunner()

    cli.main(["text", r"line one\nline two"], run=runner)

    assert runner.printed_values() == {"text": "Line One\nLine Two"}


def test_dated_label_prints_the_text_with_the_dated_template() -> None:
    runner = FakeRunner()

    exit_code = cli.main(["dated", "garage", "bin", "4"], run=runner)

    assert exit_code == 0
    assert runner.print_command[2] == str(cli.TEMPLATE_DIR / "dated.p21.json")
    assert "text=Garage Bin 4" in runner.print_command


def test_hb_label_title_cases_the_text_but_not_the_id() -> None:
    runner = FakeRunner()

    exit_code = cli.main(["hb", "#000-0123", "drill", "bits"], run=runner)

    assert exit_code == 0
    assert runner.print_command[2] == str(cli.TEMPLATE_DIR / "hb.p21.json")
    assert runner.printed_values() == {"id": "000-0123", "text": "Drill Bits"}


@pytest.mark.parametrize("template", ["pis", "time", "date"])
def test_time_stamp_labels_need_no_values(template: str) -> None:
    runner = FakeRunner()

    exit_code = cli.main([template], run=runner)

    assert exit_code == 0
    assert runner.commands == [["p21", "print", str(cli.TEMPLATE_DIR / f"{template}.p21.json")]]


@pytest.mark.parametrize("arguments", [["text", "  "], ["hb", "#", "drill bits"], ["hb", "000-0123", " "]])
def test_empty_value_is_refused_and_nothing_prints(arguments: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    runner = FakeRunner()

    exit_code = cli.main(arguments, run=runner)

    assert exit_code == cli.EXIT_USAGE
    assert runner.commands == []
    assert "is empty" in capsys.readouterr().err


def test_missing_p21_is_reported_by_name(capsys: pytest.CaptureFixture[str]) -> None:
    runner = FakeRunner(installed=False)

    exit_code = cli.main(["text", "garage bin"], run=runner)

    assert exit_code == cli.EXIT_TOOL_MISSING
    assert "`p21` is not installed" in capsys.readouterr().err


def test_printer_failure_keeps_the_p21_exit_code() -> None:
    runner = FakeRunner(print_exit_code=4)

    assert cli.main(["text", "garage bin"], run=runner) == 4


def test_every_template_has_a_file_that_uses_its_fields() -> None:
    for template in cli.TEMPLATES.values():
        text = template.path.read_text(encoding="utf-8")
        json.loads(text)
        for field in template.fields:
            assert "{{" + field + "}}" in text, f"{template.path.name} does not use {field}"


def test_typed_text_prints_in_inter_and_dates_and_numbers_in_roboto() -> None:
    for template in cli.TEMPLATES.values():
        for element in json.loads(template.path.read_text(encoding="utf-8"))["elements"]:
            font = "Inter" if element["text"] == "{{text}}" else "Roboto"
            assert element["font"] == font, f"{template.name}: {element['text']}"


def test_no_template_file_is_left_without_a_command() -> None:
    files = {path.name for path in cli.TEMPLATE_DIR.glob("*.p21.json")}

    assert files == {template.path.name for template in cli.TEMPLATES.values()}


@pytest.mark.skipif(not P21_INSTALLED, reason="needs the p21 command")
@pytest.mark.parametrize(
    "arguments",
    [
        ["text", "garage bin 4"],
        ["dated", "garage bin 4"],
        ["hb", "000-0123", "drill bits"],
        ["pis"],
        ["time"],
        ["date"],
    ],
)
def test_real_p21_prints_each_template_on_the_mock_printer(
    arguments: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("P21_DEVICE", "mock:")

    assert cli.main(arguments) == 0


def test_caps_prints_the_text_in_capital_letters_but_not_the_id() -> None:
    runner = FakeRunner()

    assert cli.main(["hb", "--caps", "000-012a", "drill bits"], run=runner) == 0

    assert runner.printed_values() == {"id": "000-012a", "text": "DRILL BITS"}


def test_copies_asks_p21_for_that_many_labels() -> None:
    one, three = FakeRunner(), FakeRunner()

    assert cli.main(["pis"], run=one) == 0
    assert cli.main(["pis", "--copies", "3"], run=three) == 0

    assert "-c" not in one.print_command
    assert three.print_command[-2:] == ["-c", "3"]


def test_the_homebox_id_line_prints_smaller_than_the_name() -> None:
    name, homebox_id = json.loads((cli.TEMPLATE_DIR / "hb.p21.json").read_text())["elements"]

    # A name of up to three lines prints larger than a third of its box, so the ID line stays the smaller one.
    assert homebox_id["max_size"] < name["h"] // 3
    assert homebox_id["y"] >= name["y"] + name["h"]
    assert homebox_id["y"] + homebox_id["h"] <= 96
