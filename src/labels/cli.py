"""The `label` command: fill one of my label templates and print it.

`p21 print` renders the template and sends it to the Nelko P21 printer.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from collections.abc import Callable, Sequence

from labels.core import (
    EXIT_TOOL_MISSING,
    EXIT_USAGE,
    LINE_BREAK,
    TEMPLATE_DIR,
    TEMPLATES,
    TEXT_FIELD,
    LabelError,
    clean_values,
    label_source,
)

__all__ = ["EXIT_TOOL_MISSING", "EXIT_USAGE", "TEMPLATES", "TEMPLATE_DIR", "main"]

PRINT_COMMAND = ("p21", "print")

Runner = Callable[..., "subprocess.CompletedProcess[str]"]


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
            command.add_argument("--caps", action="store_true", help="Print the text in capital letters")
        command.add_argument("--border", action="store_true", help="Draw a line around the label")
        command.add_argument("--copies", type=int, default=1, metavar="N", help="Print N labels (default: 1)")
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
        typed = {field: getattr(arguments, field) for field in template.fields}
        if TEXT_FIELD in typed:
            typed[TEXT_FIELD] = " ".join(typed[TEXT_FIELD])
        options = {name: getattr(arguments, name, False) for name in ("raw", "caps")}
        values = clean_values(template, typed, **options)
        command = [*PRINT_COMMAND, str(label_source(template, arguments.border))]
        for field, value in values.items():
            command += ["--var", f"{field}={value}"]
        if arguments.copies != 1:
            command += ["-c", str(arguments.copies)]
        return run_tool(run, command).returncode
    except LabelError as error:
        print(f"label: {error}", file=sys.stderr)
        return error.exit_code


if __name__ == "__main__":
    sys.exit(main())
