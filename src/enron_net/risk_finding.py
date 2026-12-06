import logging
from typing import Any

from .analyze_measures import TABLE_NAMES, WorkTables
from .analyze_sent import EARLY, MEASURE_LABEL, MEASURES, PERIOD_LABEL, VOLUME, Comparison, verdict
from .risk_release import apply_fix

log = logging.getLogger("enron_net.risk")

SAME_FINDING: dict[str, str] = {
    "hour": "none",
    "day": "none",
    "month": "none",
    "month+suppress": "suppress",
}
CLEAR = ("up", "down")
Verdicts = dict[tuple[str, str], str]


def cell(value, n_people: int) -> dict:
    return {"value": value, "n_people": int(n_people)}


def verdicts(comparisons: list[Comparison]) -> Verdicts:
    return {(c.measure, c.period): verdict(c) for c in comparisons}


def baseline_from_analyze(analyze_json: dict) -> Verdicts:
    block = next((b for b in analyze_json.get("blocks", []) if b.get("id") == "evidence"), {})
    measures = {label: key for key, label in MEASURE_LABEL.items()}
    periods = {label: key for key, label in PERIOD_LABEL.items()}
    out: Verdicts = {}
    for row in block.get("rows", []):
        value, lo, hi = (row[i]["value"] for i in (3, 4, 5))
        found = Comparison(measures[row[0]], periods[row[1]], value, lo, hi, row[6]["value"])
        out[(found.measure, found.period)] = verdict(found)
    return out


def early_changes(got: Verdicts) -> set[tuple[str, str]]:
    return {key for key, v in got.items() if key[1] in EARLY and key[0] != VOLUME and v in CLEAR}


def holds(got: Verdicts, base: Verdicts) -> bool:
    december = all(got.get((m, "dec")) == base.get((m, "dec")) for m, _, _ in MEASURES)
    return december and early_changes(got) == early_changes(base)


def finding_rows(tables, fixes, compare, base: Verdicts) -> list[list]:
    found: dict[str, Any] = {}

    def comparisons_for(fix: str) -> list[Comparison]:
        run_fix = SAME_FINDING.get(fix, fix)
        if run_fix not in found:
            fixed = apply_fix(tables, run_fix)
            found[run_fix] = compare(WorkTables(*(getattr(fixed, n) for n in TABLE_NAMES)))
        return found[run_fix]

    if "none" in fixes and verdicts(comparisons_for("none")) != base:
        log.warning("risk: compare_periods on the unfixed release differs from analyze.json")
    rows = []
    for fix in fixes:
        comps = comparisons_for(fix)
        got = verdicts(comps)
        size = max((c.n for c in comps), default=0)
        rows.append(
            [
                fix,
                *(got[(m, "dec")] for m, _, _ in MEASURES),
                cell(len(early_changes(got)), size),
                "yes" if holds(got, base) else "no",
            ]
        )
    return rows
