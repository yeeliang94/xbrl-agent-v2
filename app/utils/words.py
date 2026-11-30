"""Counts in the sentences a person reads: "1 point", "3 points", never "point(s)"."""


def counted(n: int, word: str, many: str = "") -> str:
    """`n` and the word, plural unless `n` is 1. `many` gives an irregular plural."""
    return f"{n} {word if n == 1 else many or word + 's'}"
