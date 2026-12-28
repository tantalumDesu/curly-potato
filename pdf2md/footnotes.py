"""Footnote marker and definition parsing."""

from __future__ import annotations

import re

from .text import SUPERSCRIPT_DIGITS

_SUP_TO_ASCII = str.maketrans(SUPERSCRIPT_DIGITS, "0123456789")
_SYMBOL_NAMES = {"*": "star", "†": "dagger", "‡": "ddagger", "§": "sect", "¶": "para"}

# A footnote definition starts with a marker followed by whitespace, e.g.
# "1 Adjusted for FX.", "2. Excludes one-offs", "(3) Estimate", "* Preliminary".
# "1.5 million" does not match because the marker must be followed by whitespace.
# A marker may also sit glued to the first word ("*New spell described…"), but
# only for symbol and superscript-digit markers: an ASCII digit glued to a
# letter is part of the word ("2nd level", "1.5 million"), never a marker.
DEF_RE = re.compile(
    r"^\s*(?:(\(\d{1,3}\)|\d{1,3}|[*†‡§¶]{1,3}|[⁰¹²³⁴⁵⁶⁷⁸⁹]{1,3})(?:[.)]\s+|\s+)"
    r"|([*†‡§¶⁰¹²³⁴⁵⁶⁷⁸⁹])(?=[A-Za-z]))(\S.*)$"
)

# Table rows whose first column is a score range ("30 or higher Pool of the
# Endless: …", "10 or more ranks in Hide …") start with what looks like a
# marker, but the digit belongs to the range phrase: a real note never
# continues as "or higher"/"or more". Both note collectors screen for this.
OR_COMPARATIVE_RE = re.compile(r"or (?:higher|lower|more|less|fewer)\b", re.IGNORECASE)


def sup_to_ascii(text: str) -> str:
    """Turn superscript digit glyphs ("¹²") into plain digits ("12")."""
    return text.translate(_SUP_TO_ASCII)


def normalize_label(raw: str) -> str:
    """Turn a marker as printed ("¹", "(2)", "*") into a markdown-safe label."""
    text = sup_to_ascii(raw).strip().strip("().").strip()
    if text.isdigit():
        return text.lstrip("0") or "0"
    return "".join(_SYMBOL_NAMES.get(ch, "x") for ch in text) or "note"
