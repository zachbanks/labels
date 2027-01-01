"""The label templates and the cleanup of their values. Every front end uses this module."""

from __future__ import annotations

import json
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from labels.titlecase import title_case

TEMPLATE_DIR = Path(__file__).parent / "templates"
LINE_BREAK = "\\n"
ID_PREFIX = "#"

# The border, in printer dots. The frame stays off the label edge, because the paper can sit a little
# off center. The template content is scaled into the space inside the frame.
BORDER_X, BORDER_Y, BORDER_WIDTH, BORDER_HEIGHT, BORDER_STROKE, BORDER_RADIUS = 3, 3, 278, 90, 2, 8
BORDER_PADDING = 5
LABEL_WIDTH, LABEL_HEIGHT = 284, 96  # shortcut: every template is 14x40; read `media` when one is not
BORDER_DIR = Path(tempfile.gettempdir()) / "labels-border"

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


def clean_values(
    template: Template, values: Mapping[str, str], raw: bool = False, caps: bool = False
) -> dict[str, str]:
    """Return the value for each field of the template, cleaned for print.

    Args:
        template: The template to fill.
        values: The values as the user gave them. Values that the template does not use are dropped.
        raw: Keep the text as typed (no Title Case).
        caps: Print the text in capital letters. It wins over `raw`.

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
    if TEXT_FIELD in cleaned and caps:
        cleaned[TEXT_FIELD] = cleaned[TEXT_FIELD].upper()
    elif TEXT_FIELD in cleaned and not raw:
        cleaned[TEXT_FIELD] = title_case(cleaned[TEXT_FIELD])
    return cleaned


def label_source(template: Template, border: bool) -> Path:
    """Return the label file to print: the template file, or a copy with a border around it.

    The copy has a frame, and each element of the template is scaled to fit inside the frame.
    Text with no fixed size then fits its smaller box by itself.

    Args:
        template: The template to print.
        border: Draw a line around the label.
    """
    if not border:
        return template.path
    label = json.loads(template.path.read_text(encoding="utf-8"))
    inset = BORDER_STROKE + BORDER_PADDING
    x_scale = (BORDER_WIDTH - 2 * inset) / LABEL_WIDTH
    y_scale = (BORDER_HEIGHT - 2 * inset) / LABEL_HEIGHT
    for element in label["elements"]:
        element["x"] = BORDER_X + inset + round(element["x"] * x_scale)
        element["y"] = BORDER_Y + inset + round(element["y"] * y_scale)
        element["w"] = int(element["w"] * x_scale)
        element["h"] = int(element["h"] * y_scale)
    frame = {"type": "rect", "x": BORDER_X, "y": BORDER_Y, "w": BORDER_WIDTH, "h": BORDER_HEIGHT}
    label["elements"].insert(0, {**frame, "stroke": BORDER_STROKE, "radius": BORDER_RADIUS})
    BORDER_DIR.mkdir(parents=True, exist_ok=True)
    path = BORDER_DIR / template.path.name
    path.write_text(json.dumps(label), encoding="utf-8")
    return path
