"""The `label` command: fill one of my label templates and print it.

`p21 print` renders the template and sends it to the Nelko P21 printer.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from labels.titlecase import title_case

TEMPLATE_DIR = Path(__file__).parent / "templates"
PRINT_COMMAND = ("p21", "print")
LINE_BREAK = "\\n"
ID_PREFIX = "#"

EXIT_USAGE = 2
EXIT_TOOL_MISSING = 127

Runner = Callable[..., "subprocess.CompletedProcess[str]"]


class LabelError(Exception):
    """A label that cannot print. The message tells the user what to do."""

    def __init__(self, message: str, exit_code: int) -> None:
        """Keep the exit code that `main` returns for this error."""
        super().__init__(message)
        self.exit_code = exit_code


@dataclass(frozen=True)
class Template:
    """One label template and the values that it needs.

    Attributes:
        name: The command name, and the template file name without `.p21.json`.
        summary: One line for `label --help`.
        fields: The `{{name}}` values in the template file, in command-line order.
            The last field takes all the words that remain.
    """

    name: str
    summary: str
    fields: tuple[str, ...] = ()

    @property
    def path(self) -> Path:
        """Return the template file."""
        return TEMPLATE_DIR / f"{self.name}.p21.json"


TEXT_FIELD = "text"
ID_FIELD = "id"
TEMPLATES = {
    template.name: template
    for template in (
        Template("text", "Text, sized to fit and centered", (TEXT_FIELD,)),
        Template("hb", "Text on line 1 and `HB ID: #<id>` on line 2", (ID_FIELD, TEXT_FIELD)),
        Template("pis", "`PIS:` and the date and time"),
        Template("time", "The date and time"),
    )
}


def build_parser() -> argparse.ArgumentParser:
    """Build the parser: one subcommand for each template."""
    parser = argparse.ArgumentParser(prog="label", description="Print a label on the Nelko P21 printer.")
    commands = parser.add_subparsers(dest="template", required=True, metavar="TEMPLATE")
    for template in TEMPLATES.values():
        command = commands.add_parser(template.name, help=template.summary, description=template.summary)
        for field in template.fields[:-1]:
            command.add_argument(field, help=f"The {field} to print")
        if TEXT_FIELD in template.fields:
            command.add_argument(TEXT_FIELD, nargs="+", help=f"The text to print. {LINE_BREAK} starts a new line")
            command.add_argument("--raw", action="store_true", help="Keep the text as typed (no Title Case)")
    return parser


def run_tool(run: Runner, command: Sequence[str], **options: object) -> subprocess.CompletedProcess[str]:
    """Run an external tool.

    Raises:
        LabelError: The tool is not installed.
    """
    try:
        return run(list(command), **options)
    except FileNotFoundError as error:
        message = f"`{command[0]}` is not installed or not on PATH. Install it, then run the command again."
        raise LabelError(message, EXIT_TOOL_MISSING) from error


def read_values(template: Template, arguments: argparse.Namespace) -> dict[str, str]:
    """Return the value for each field of the template, cleaned for print.

    Raises:
        LabelError: A value is empty.
    """
    values: dict[str, str] = {}
    for field in template.fields:
        value = getattr(arguments, field)
        if field == TEXT_FIELD:
            value = " ".join(value).replace(LINE_BREAK, "\n").strip()
        elif field == ID_FIELD:
            value = value.strip().removeprefix(ID_PREFIX)
        if not value.strip():
            raise LabelError(f"The {field} is empty. Give a {field} to print.", EXIT_USAGE)
        values[field] = value
    if TEXT_FIELD in values and not arguments.raw:
        values[TEXT_FIELD] = title_case(values[TEXT_FIELD])
    return values


def main(argv: Sequence[str] | None = None, run: Runner = subprocess.run) -> int:
    """Print one label.

    Args:
        argv: The command-line words. None reads `sys.argv`.
        run: Runs `p21`. Tests replace it.

    Returns:
        0 when `p21` accepted the label, the `p21` exit code when it did not,
        EXIT_USAGE for a bad value, or EXIT_TOOL_MISSING for a tool that is not installed.
    """
    arguments = build_parser().parse_args(argv)
    template = TEMPLATES[arguments.template]
    try:
        values = read_values(template, arguments)
        command = [*PRINT_COMMAND, str(template.path)]
        for field, value in values.items():
            command += ["--var", f"{field}={value}"]
        return run_tool(run, command).returncode
    except LabelError as error:
        print(f"label: {error}", file=sys.stderr)
        return error.exit_code


if __name__ == "__main__":
    sys.exit(main())
