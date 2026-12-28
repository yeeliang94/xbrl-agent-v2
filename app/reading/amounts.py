"""Amounts as financial statements print them, for search and for comparing two readings.

1,284,300 and (45,200) and -45,200 and 45,200.00 and RM45,200 are all amounts. A currency or
word may touch an amount; a digit, a decimal point or a thousands comma may not, so 200 is never
found inside 45,200.
"""
from __future__ import annotations

import re
from typing import Optional

_CURRENCY = r"(?:(?:RM|MYR|USD|SGD|EUR|GBP|AUD|HKD|CNY|RMB|JPY|US\$|S\$|[$£€¥])\s*)?"
_NUMBER = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
_AMOUNT = re.compile(
    rf"(?<![\d.,])(?:[(]\s*{_CURRENCY}{_NUMBER}\s*\)|[-−]\s*{_CURRENCY}{_NUMBER}|{_NUMBER})(?!\d|[.,]\d)",
    re.IGNORECASE,
)
_STRIP_CURRENCY = re.compile(r"^(?:RM|MYR|USD|SGD|EUR|GBP|AUD|HKD|CNY|RMB|JPY|US\$|S\$|[$£€¥])\s*", re.I)


def amount_key(text: str, *, signed: bool = False) -> Optional[str]:
    """An amount's digits without commas or zero decimals; with `signed`, a minus for brackets or a
    minus sign. 45200, 45,200, (45,200), (RM 45,200), -45,200 and 45,200.00 all give 45200 (signed:
    -45200 for the bracketed and minus forms). None when `text` is not one amount."""
    text = text.strip()
    if text.startswith("(") and text.endswith(")"):
        negative, inner = True, text[1:-1].strip()
    elif text.startswith(("-", "−")):
        negative, inner = True, text[1:].strip()
    else:
        negative, inner = False, text
    if inner.startswith(("-", "−")):
        negative, inner = True, inner[1:].strip()
    digits = _STRIP_CURRENCY.sub("", inner).replace(",", "")
    if not re.fullmatch(r"\d+(?:\.\d+)?", digits):
        return None
    whole, _, decimals = digits.partition(".")
    whole, decimals = whole.lstrip("0") or "0", decimals.rstrip("0")
    key = f"{whole}.{decimals}" if decimals else whole
    return f"-{key}" if signed and negative and key != "0" else key


def amounts(text: str) -> list[tuple[int, str]]:
    """(position, amount as printed) for every amount in `text`."""
    return [(m.start(), m.group()) for m in _AMOUNT.finditer(text)]
