"""Title Case for label text."""

from __future__ import annotations

import re

# Short words that stay in lower case, except as the first or last word of a line or after a colon.
MINOR_WORDS = frozenset(
    {
        "a",
        "an",
        "the",
        "and",
        "but",
        "or",
        "nor",
        "for",
        "so",
        "yet",
        "as",
        "at",
        "by",
        "in",
        "of",
        "on",
        "to",
        "up",
        "per",
        "via",
        "vs",
    }
)
COMPOUND_SEPARATOR = "-"
SUBTITLE_MARK = ":"
_SPACES = re.compile(r"(\s+)")
_FIRST_LETTER = re.compile(r"[^\W\d_]")


def title_case(text: str) -> str:
    """Return the text in Title Case.

    Minor words stay in lower case, except as the first or last word of a line or after a colon.
    A word that already has a capital letter (NASA, eBay) or starts with a digit (12mm) stays as typed.
    Each part of a hyphenated word gets a capital. Spaces and line breaks stay as typed.

    Example:
        >>> title_case("the lord of the rings")
        'The Lord of the Rings'
    """
    return "\n".join(_title_case_line(line) for line in text.split("\n"))


def _title_case_line(line: str) -> str:
    pieces = _SPACES.split(line)
    word_positions = [index for index, piece in enumerate(pieces) if piece and not piece.isspace()]
    starts_title = True
    for index in word_positions:
        word = pieces[index]
        is_edge = starts_title or index == word_positions[-1]
        if is_edge or word.lower() not in MINOR_WORDS:
            word = COMPOUND_SEPARATOR.join(_capitalize(part) for part in word.split(COMPOUND_SEPARATOR))
        pieces[index] = word
        starts_title = word.endswith(SUBTITLE_MARK)
    return "".join(pieces)


def _capitalize(word: str) -> str:
    """Give the word a capital first letter, unless it has a capital or starts with a digit."""
    if word != word.lower() or word[:1].isdigit():
        return word
    return _FIRST_LETTER.sub(lambda match: match.group().upper(), word, count=1)
