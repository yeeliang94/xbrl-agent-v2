"""Did a change help? Two rounds compared filing by filing, on the same cases.

Each filing's old and new scores are paired, so a hard filing does not drown
the change. A company's filings are averaged first: they are much alike, so
three years of one company are not three pieces of evidence. The verdict is
better, worse or cannot tell, from a 95% range of the average difference.

Only the two headline measures can make a change "better". With six measures,
one would often look better by chance. Any of the six can make it "worse",
and more wrong figures that nobody was pointed to than before blocks it. The
count is compared, not the cells: the agents vary, so even a much better
version gets some cell wrong that the old one had right.
"""
from __future__ import annotations

from collections import defaultdict
from math import sqrt
from statistics import mean, stdev
from typing import Callable, Optional

from evaluation.report import commit

HEADLINE: dict[str, Callable[[dict], Optional[float]]] = {
    "Figures recovered": lambda f: f["figures"]["recovered"],
    "Note text kept": lambda f: f["notes"]["kept"],
}
MEASURES: dict[str, Callable[[dict], Optional[float]]] = {
    **HEADLINE,
    "Figures correct as submitted": lambda f: f["figures"]["correct"],
    "Figures not wrong without a flag": lambda f: f["figures"]["safe"],
    "Notes in the right field": lambda f: f["notes"]["placed"],
    "Notes with nothing added": lambda f: f["notes"]["nothing_added"],
}
FEWEST = 5       # fewer companies than this cannot give a verdict
# The 97.5% point of Student's t by degrees of freedom; between two entries the smaller entry's is used.
_T = {4: 2.776, 5: 2.571, 6: 2.447, 7: 2.365, 8: 2.306, 9: 2.262, 10: 2.228, 12: 2.179, 14: 2.145, 16: 2.120,
      18: 2.101, 20: 2.086, 25: 2.060, 30: 2.042, 40: 2.021, 60: 2.000}
BETTER, WORSE, CANNOT_TELL = "better", "worse", "cannot tell"


def _by_case(scored: dict) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for f in scored["filings"]:
        out.setdefault(f["case"], []).append(f)
    return out


def _average(filings: list[dict], measure: Callable) -> Optional[float]:
    values = [v for f in filings if (v := measure(f)) is not None]
    return mean(values) if values else None


def verdict(differences: list[float]) -> dict:
    """The average difference, its 95% range, and what it says."""
    n = len(differences)
    if n < FEWEST:
        return {"companies": n, "change": round(mean(differences), 4) if n else None, "range": None, "verdict": CANNOT_TELL}
    middle, wide = mean(differences), _T[max(k for k in _T if k <= n - 1)] * stdev(differences) / sqrt(n)
    said = BETTER if middle - wide > 0 else WORSE if middle + wide < 0 else CANNOT_TELL
    return {"companies": n, "change": round(middle, 4), "range": [round(middle - wide, 4), round(middle + wide, 4)],
            "verdict": said}


def _unflagged(filings: list[dict]) -> Optional[float]:
    """Wrong figures nobody was pointed to, a filing. A filing that failed left none to be wrong, so it is not counted."""
    return _average([f for f in filings if f["finished"]], lambda f: f["figures"]["wrong_not_flagged"])


def compare(old: dict, new: dict) -> dict:
    """Two scored rounds. Only cases in both are compared, and the rest are counted."""
    before, after = _by_case(old), _by_case(new)
    both = sorted(set(before) & set(after))
    measures = {}
    for name, measure in MEASURES.items():
        by_company: dict[str, list[tuple[float, float]]] = defaultdict(list)
        for c in both:
            a, b = _average(before[c], measure), _average(after[c], measure)
            if a is not None and b is not None:
                by_company[after[c][0]["company"]].append((a, b))
        pairs = [(mean(a for a, _ in some), mean(b for _, b in some)) for some in by_company.values()]
        measures[name] = {"old": round(mean(a for a, _ in pairs), 4) if pairs else None,
                          "new": round(mean(b for _, b in pairs), 4) if pairs else None,
                          **verdict([b - a for a, b in pairs])}
    counts = [(a, b) for c in both if (a := _unflagged(before[c])) is not None and (b := _unflagged(after[c])) is not None]
    unflagged = [sum(side) for side in zip(*counts)] or [0, 0]
    # Finished only in the new round: said beside the verdict. A filing that failed is no better than one with a wrong
    # figure, so finishing it never blocks a gain.
    first_time = sum(b for c in both if _unflagged(before[c]) is None and (b := _unflagged(after[c])) is not None)
    blocked = unflagged[1] > unflagged[0] + 1e-9     # not rounded: with many repeats a rise can be small
    if any(m["verdict"] == WORSE for m in measures.values()):
        overall = WORSE
    elif any(measures[name]["verdict"] == BETTER for name in HEADLINE) and not blocked:
        overall = BETTER
    else:
        overall = CANNOT_TELL

    def settings(rounds: dict[str, list[dict]]) -> list[str]:
        return sorted({f"{commit(f)}, " + "/".join(sorted(set((f["models"] or {}).values()))) for c in both for f in rounds[c]})
    return {"old": old["label"], "new": new["label"], "cases": both, "only_old": len(set(before) - set(after)),
            "only_new": len(set(after) - set(before)), "measures": measures, "blocked": blocked, "unflagged": [round(n, 2) for n in unflagged],
            "unflagged_first_time": round(first_time, 2),
            "unfinished": [sum(not f["finished"] for c in both for f in r[c]) for r in (before, after)],
            "old_ran_on": settings(before), "new_ran_on": settings(after), "overall": overall}
