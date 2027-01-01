"""The label templates and the cleanup of their values. Every front end uses this module."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from labels.titlecase import title_case

TEMPLATE_DIR = Path(__file__).parent / "templates"
LINE_BREAK = "\\n"
ID_PREFIX = "#"

EXIT_USAGE = 2
EXIT_TOOL_MISSING = 127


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
        # shortcut: the date of `dated` and `date` is the print day, not the request day (they differ
        # only when a job waits over midnight). Fill `date` in the API like `datetime` if that matters.
        Template("dated", "Text on line 1 and the date, small, on line 2", (TEXT_FIELD,)),
        Template("hb", "Text on line 1 and `HB ID: #<id>` on line 2", (ID_FIELD, TEXT_FIELD)),
        Template("pis", "`PIS:` and the date and time"),
        Template("time", "The date and time"),
        Template("date", "The date"),
    )
}


def clean_values(template: Template, values: Mapping[str, str], raw: bool = False) -> dict[str, str]:
    """Return the value for each field of the template, cleaned for print.

    Args:
        template: The template to fill.
        values: The values as the user gave them. Values that the template does not use are dropped.
        raw: Keep the text as typed (no Title Case).

    Raises:
        LabelError: A value is missing or empty.
    """
    cleaned: dict[str, str] = {}
    for field in template.fields:
        value = values.get(field, "").strip()
        if field == TEXT_FIELD:
            value = value.replace(LINE_BREAK, "\n").strip()
        elif field == ID_FIELD:
            value = value.removeprefix(ID_PREFIX).strip()
        if not value:
            raise LabelError(f"The {field} is empty. Give a {field} to print.", EXIT_USAGE)
        cleaned[field] = value
    if TEXT_FIELD in cleaned and not raw:
        cleaned[TEXT_FIELD] = title_case(cleaned[TEXT_FIELD])
    return cleaned
