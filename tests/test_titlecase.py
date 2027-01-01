"""Title Case for label text."""

import pytest

from labels.titlecase import title_case


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("garage bin 4", "Garage Bin 4"),
        ("the lord of the rings", "The Lord of the Rings"),
        ("screws for the shop", "Screws for the Shop"),
        ("what is this for", "What Is This For"),
        ("parts: a list", "Parts: A List"),
        ("usb-c cables", "Usb-C Cables"),
        ("eBay returns and NASA parts", "eBay Returns and NASA Parts"),
        ("don't drop", "Don't Drop"),
        ("(spare) keys", "(Spare) Keys"),
        ("12mm bolts", "12mm Bolts"),
        ("line one\nof the label", "Line One\nOf the Label"),
        ("  two   spaces ", "  Two   Spaces "),
        ("", ""),
    ],
)
def test_title_case(text: str, expected: str) -> None:
    assert title_case(text) == expected
