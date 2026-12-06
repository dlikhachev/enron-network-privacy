import json
import sys
import time
from typing import Any

from . import config, leakscan
from .analyze_measures import (
    TABLE_NAMES,
    Period,
    WorkTables,
    cell,
    find_period,
    load_tables,
    month_range,
)
from .analyze_network import monthly_networks, retention
from .analyze_sent import (
    KIND,
    LEVEL,
    MEASURE_LABEL,
    MEASURES,
    N_COMPARISONS,
    PERIOD_LABEL,
    PERIODS,
    UNIT,
    Comparison,
    compare_periods,
    owners_present,
    verdict,
)
from .analyze_text import (
    finding_text,
    found_table,
    limits_small,
    method_text,
    retention_text,
    short_blocks,
    statement_block,
    sure_text,
)

__all__ = [
    "TABLE_NAMES",
    "Comparison",
    "Period",
    "WorkTables",
    "analyze_tables",
    "compare_periods",
    "main",
    "month_range",
    "run",
    "verdict",
]

OUTSIDE_COLUMN = (
    "Share of all Enron emails sent outside, % (everyone in the collection; "
    "not comparable with the finding)"
)
COLUMNS = [
    "Measure",
    "Period",
    "Unit",
    "Change from Jan–Mar 2001",
    "Lower end of range",
    "Upper end of range",
    "Owners compared",
]


def _evidence_table(comps: list[Comparison]) -> dict:
    rows: list[list[Any]] = [
        [
            MEASURE_LABEL[c.measure],
            PERIOD_LABEL[c.period],
            UNIT[KIND[c.measure]],
            cell(c.value, c.n),
            cell(c.lo, c.n),
            cell(c.hi, c.n),
            cell(c.n, c.n),
        ]
        for c in comps
    ]
    return {"id": "evidence", "type": "table", "columns": COLUMNS, "rows": rows}


def _network_blocks(nets) -> list[dict]:
    rows: list[list[Any]] = [
        [
            n.month,
            cell(n.people, n.people),
            cell(n.links, n.people),
            cell(n.emails, n.people),
            cell(n.colleagues, n.people),
            cell(n.outside_share, n.senders),
        ]
        for n in nets
    ]
    table = {
        "id": "network",
        "type": "table",
        "columns": [
            "Month",
            "People active",
            "Links",
            "Emails",
            "Different colleagues per person (average)",
            OUTSIDE_COLUMN,
        ],
        "rows": rows,
        "decimals": {"4": 1, "5": 1},
    }
    chart = {
        "id": "network_chart",
        "type": "line_chart",
        "figure": "network",
        "x": "month",
        "y": "colleagues_avg",
        "months": [n.month for n in nets],
        "series": [
            {
                "label": "colleagues_avg",
                "cells": [cell(n.colleagues, n.people) for n in nets],
            }
        ],
        "from_zero": True,
        "marks": {"events": True},
    }
    return [table, chart]


def _retention_table(ret) -> dict:
    rows: list[list[Any]] = [
        [r.period, cell(r.owners, r.owners), cell(r.emails, r.owners), cell(r.share, r.owners)]
        for r in ret
    ]
    return {
        "id": "retention",
        "type": "table",
        "columns": [
            "Period",
            "Senders",
            "Sent emails also found in other mailboxes",
            "Also in own mailbox (%)",
        ],
        "rows": rows,
    }


def _owners_table(present: dict[str, int]) -> dict:
    rows: list[list[Any]] = [[label, cell(present[key], present[key])] for key, label, _ in PERIODS]
    return {
        "id": "owners_per_period",
        "type": "table",
        "columns": ["Period", "Owners present"],
        "rows": rows,
    }


def _params(period: Period | None, T, boot: int, seed: int) -> dict:
    params = {
        "T": T,
        "B": boot,
        "seed": seed,
        "level": LEVEL,
        "comparisons": N_COMPARISONS,
        "min_people": config.MIN_PEOPLE,
        "min_sent": config.MIN_SENT,
        "measures": [key for key, _, _ in MEASURES],
    }
    if period is not None:
        params |= {"period_start": period.start, "period_end": period.end}
    return params


def analyze_tables(
    tables: WorkTables, T=None, boot: int | None = None, seed: int | None = None
) -> dict:
    boot = config.BOOTSTRAP_B if boot is None else boot
    seed = config.SEED if seed is None else seed
    comps = compare_periods(tables, boot, seed)
    nets = monthly_networks(tables)
    ret = retention(tables)
    blocks = [
        *short_blocks(comps),
        *_network_blocks(nets),
        statement_block(comps),
        found_table(comps),
        sure_text(comps, ret),
        finding_text(comps),
        _evidence_table(comps),
        method_text(comps, ret),
        limits_small(comps),
        retention_text(ret),
        _retention_table(ret),
        _owners_table(owners_present(tables)),
    ]
    return {
        "step": "analyze",
        "title": "Finding",
        "params": _params(find_period(tables), T, boot, seed),
        "blocks": blocks,
    }


def run(boot: int | None = None) -> int:
    work = config.work_dir()
    tables = load_tables(work)
    clean = work / "report" / "clean.json"
    T = json.loads(clean.read_text())["params"].get("T") if clean.exists() else None
    doc = analyze_tables(tables, T, boot)
    out = work / "report" / "analyze.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(doc, indent=2, allow_nan=False) + "\n")
    return 0


def main(argv: list[str] | None = None) -> int:
    started = time.perf_counter()
    try:
        run()
        findings, _ = leakscan.scan_paths([config.work_dir()])
    except Exception as exc:
        print(f"analyze: failed ({type(exc).__name__})", file=sys.stderr)
        return 1
    if findings:
        print(
            f"analyze: leak scan found {len(findings)} problem(s) in the work folder",
            file=sys.stderr,
        )
        return 1
    print(f"analyze: done in {time.perf_counter() - started:.1f} s", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
