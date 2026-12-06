import json
import logging
import sys
import time

import pandas as pd

from . import config, leakscan
from .analyze import TABLE_NAMES, Period, WorkTables
from .analyze import compare_periods as analyze_compare
from .analyze_sent import MEASURES
from .risk_attacks import ATTACKS, MAX_ROUNDS, TOP_N, run_attacks, stats, top_people
from .risk_finding import baseline_from_analyze, cell, finding_rows
from .risk_release import (
    FIXES,
    KNOWN_FIXES,
    all_band_labels,
    apply_fix,
    band_label,
    band_width,
    labels_from_key,
    release,
)

__all__ = [
    "ATTACKS",
    "FIXES",
    "KNOWN_FIXES",
    "all_band_labels",
    "apply_fix",
    "assess",
    "band_label",
    "band_width",
    "baseline_from_analyze",
    "labels_from_key",
    "main",
    "release",
    "run",
    "run_attacks",
]

log = logging.getLogger("enron_net.risk")

NOT_RUN = ("hour", "week")
TIME_TOLERANCE = 2.0
RISK_COLUMNS = [
    "attack",
    "fix",
    "re-identified %",
    "re-identified among people kept %",
    "one candidate %",
    "two to nine candidates %",
    "ten or more candidates %",
    "removed by fix %",
    "median candidates",
    "most active re-identified %",
    "owners re-identified %",
    "finding holds",
]
FINDING_COLUMNS = [
    "fix",
    *(f"December: {label}" for _, label, _ in MEASURES),
    "clear changes before October",
    "finding holds",
]
FIX_WORDS = {
    "none": "None",
    "hour": "Times rounded to the hour",
    "day": "Times rounded to the day",
    "week": "Times rounded to the week",
    "month": "Times rounded to the month",
    "suppress": "People with few emails hidden",
    "month+suppress": "Month + hide few-email people",
}
SIMPLE_COLUMNS = [
    "Fix we tried",
    "People removed (%)",
    "People recognised (%, of those left, strongest test)",
    "2001 finding still holds?",
]
HEADLINE_TEMPLATE = (
    "No fix we tested makes the coded network safe. With the best fix that keeps the finding "
    "({best_fix}), {all_pct}% of the people left can still be recognised by the strongest "
    "test ({top_band} of the most active). Rounding times {time_verb} how many people can be "
    "recognised: {none_rm}% with no fix, {month_rm}% with month. Hiding people with few "
    "emails removes {removed_pct}% of people {supp_clause} ({supp_kept}% of those left). We "
    "release only the aggregate tables in PRESENTATION.md and APPENDIX.md, "
    "where every number about people covers at least {param:min_people} people."
)
SHORT_TEMPLATE = (
    "**Privacy.** We replaced every person with a code. Our tests still show that about "
    "{in_ten} in {ten} people can be recognised from the coded email network, because the "
    "original Enron emails are public. So we publish only totals that cover at least "
    "{param:min_people} people."
)
LIMITS_TEMPLATE = (
    "These rates are a minimum: our attacks are not the strongest possible. We assume the "
    "attacker can rebuild our network from the public emails and knows which fix we used. If "
    "the key leaks, every code can be reversed, because addresses are easy to guess. A fix "
    "that treats everyone the same way cannot stop the rebuild attack; only removing or "
    "scrambling the individual records would. Ideas we describe but did not test: dropping "
    "not saying whether someone was in To or Cc, publishing only totals, adding random noise."
)


def _pct(count: int, n: int) -> float:
    return round(100.0 * count / n, 1) if n else 0.0


def _attack_results(tables, fixes, labels, period, populations, started):
    results: dict[tuple[str, str], dict] = {}
    rebuild_meta = {}
    for fix in fixes:
        fixed = release(apply_fix(tables, fix))
        attacked = run_attacks(fixed, labels, period)
        for attack, got in attacked.items():
            results[(attack, fix)] = {
                pop: stats(members, got) for pop, members in populations.items()
            }
            if attack == "rebuild_match":
                rebuild_meta[fix] = {"rounds": got.rounds, "converged": bool(got.converged)}
                if not got.converged:
                    log.warning("risk: rebuild attack did not converge for fix %s", fix)
        log.info("risk: fix %s done at %.1fs", fix, time.monotonic() - started)
    return results, rebuild_meta


def _risk_rows(results, fixes, holds_by_fix) -> list[list]:
    rows = []
    for attack in ATTACKS:
        for fix in fixes:
            s = results[(attack, fix)]
            a = s["all"]
            n = a["n"]
            rows.append(
                [
                    attack,
                    fix,
                    cell(_pct(a["reid"], n), n),
                    cell(_pct(a["reid"], n - a["removed"]), n - a["removed"]),
                    cell(_pct(a["k1"], n), n),
                    cell(_pct(a["k2_9"], n), n),
                    cell(_pct(a["k10"], n), n),
                    cell(_pct(a["removed"], n), n),
                    cell(a["median_k"], n),
                    band_label(s["top50"]["reid"], s["top50"]["n"]),
                    band_label(s["owners"]["reid"], s["owners"]["n"]),
                    holds_by_fix[fix],
                ]
            )
    return rows


def _kept_pct(results, pop, attack, fix):
    st = results[(attack, fix)][pop]
    return _pct(st["reid"], st["n"] - st["removed"])


def _simple_table(results, fixes, holds_by_fix) -> dict:
    rows = []
    for fix in fixes:
        st = results[(ATTACKS[0], fix)]["all"]
        n_kept = st["n"] - st["removed"]
        worst = max(_kept_pct(results, "all", a, fix) for a in ATTACKS)
        rows.append(
            [
                FIX_WORDS[fix],
                cell(round(_pct(st["removed"], st["n"])), st["n"]),
                cell(round(worst), n_kept),
                holds_by_fix[fix],
            ]
        )
    return {"id": "risk_simple", "type": "table", "columns": SIMPLE_COLUMNS, "rows": rows}


RESULT_TEMPLATE = (
    "**Result:** Codes alone do not protect people here. Even with the best fix that keeps "
    "the finding, "
    "about {in_ten} in {ten} people can still be recognised. So we publish only totals about "
    "at least {param:min_people} people, never the coded network."
)
TIME_BULLET = {
    "barely changes": "Rounding times barely helps.",
    "reduces": "Rounding times helps somewhat, but not enough.",
}


def _means(headline: dict) -> dict:
    cells, labels = headline["cells"], headline["labels"]
    items = [f"- {TIME_BULLET.get(labels['time_verb'], 'Rounding times does not help.')}"]
    out = {}
    removed = cells["removed_pct"]
    if removed["value"] is not None:
        out["k"] = cell(round(removed["value"] / 10), removed["n_people"])
        out["ten"] = cell(10, removed["n_people"])
        rest = (
            "the rest are even easier to recognise"
            if "easier" in labels["supp_clause"]
            else "the rest are recognised about as often as before"
        )
        items.append(
            "- Hiding people with few emails removes about {k} in {ten} people, and " + rest + "."
        )
    items += [
        "- We expect that only publishing totals, or adding random noise, protects people; we did "
        "not test this.",
        "- Our tests are not the strongest possible, so the real risk may be higher.",
        "- If the key leaks, all codes can be reversed.",
    ]
    return {
        "id": "risk_means",
        "type": "text",
        "template": "\n".join(items),
        "cells": out,
        "labels": {},
    }


def _result(headline: dict) -> dict:
    pct = headline["cells"]["all_pct"]
    return {
        "id": "risk_result",
        "type": "text",
        "template": RESULT_TEMPLATE,
        "cells": {
            "in_ten": cell(round(pct["value"] / 10), pct["n_people"]),
            "ten": cell(10, pct["n_people"]),
        },
        "labels": {},
    }


def _short(headline: dict) -> dict:
    pct = headline["cells"]["all_pct"]
    return {
        "id": "short_risk",
        "type": "text",
        "template": SHORT_TEMPLATE,
        "cells": {
            "in_ten": cell(round(pct["value"] / 10), pct["n_people"]),
            "ten": cell(10, pct["n_people"]),
        },
        "labels": {},
    }


def _headline(results, fixes, holds_by_fix) -> tuple[dict, str]:
    def worst(fix):
        return max(_kept_pct(results, "all", a, fix) for a in ATTACKS)

    def rebuild_kept(fix):
        if fix not in fixes:
            return cell(None, 0)
        st = results[(ATTACKS[0], fix)]["all"]
        return cell(worst(fix), st["n"] - st["removed"])

    def removed_share(fix):
        if fix not in fixes:
            return cell(None, 0)
        st = results[("rebuild_match", fix)]["all"]
        return cell(_pct(st["removed"], st["n"]), st["n"])

    keeps = [f for f in fixes if holds_by_fix.get(f) == "yes"] or list(fixes)
    best = min(keeps, key=worst)
    top = results[(ATTACKS[0], best)]
    n_kept = top["all"]["n"] - top["all"]["removed"]
    n_top_kept = top["top50"]["n"] - top["top50"]["removed"]
    top_reid = max(results[(a, best)]["top50"]["reid"] for a in ATTACKS)
    none_rm, month_rm, supp_kept = (rebuild_kept(f)["value"] for f in ("none", "month", "suppress"))
    if none_rm is None or month_rm is None:
        time_verb = "changes"
    elif abs(month_rm - none_rm) < TIME_TOLERANCE:
        time_verb = "barely changes"
    else:
        time_verb = "reduces" if month_rm < none_rm else "raises"
    if supp_kept is not None and none_rm is not None and supp_kept > none_rm:
        supp_clause = "and makes the rest easier to re-identify"
    else:
        supp_clause = "and the rest are re-identified at the rate shown"
    block = {
        "id": "headline",
        "type": "text",
        "template": HEADLINE_TEMPLATE,
        "cells": {
            "all_pct": cell(worst(best), n_kept),
            "none_rm": rebuild_kept("none"),
            "month_rm": rebuild_kept("month"),
            "removed_pct": removed_share("suppress"),
            "supp_kept": rebuild_kept("suppress"),
        },
        "labels": {
            "top_band": band_label(top_reid, n_top_kept),
            "best_fix": FIX_WORDS[best].lower(),
            "time_verb": time_verb,
            "supp_clause": supp_clause,
        },
    }
    return block, best


def assess(
    tables,
    persons: pd.DataFrame,
    analyze_json: dict,
    owners: list[str] | None = None,
    fixes=FIXES,
    compare=None,
) -> dict:
    started = time.monotonic()
    params_in = analyze_json["params"]
    period = Period(params_in["period_start"], params_in["period_end"])
    compare = compare if compare is not None else analyze_compare
    base = baseline_from_analyze(analyze_json)
    if not base:
        raise ValueError("analyze.json lacks the evidence table")

    unfixed = release(tables)
    people = sorted(set(unfixed["sender_person"]) | set(unfixed["recipient_person"]))
    labels = labels_from_key(persons, people)
    owner_set = set(tables.owners["owner_person"]) if owners is None else set(owners)
    populations = {
        "all": people,
        "top50": top_people(unfixed, period),
        "owners": [p for p in people if p in owner_set],
    }
    results, rebuild_meta = _attack_results(tables, fixes, labels, period, populations, started)
    check_rows = finding_rows(tables, fixes, compare, base)
    holds_by_fix = {r[0]: r[-1] for r in check_rows}
    rows = _risk_rows(results, fixes, holds_by_fix)
    headline, best = _headline(results, fixes, holds_by_fix)
    simple = _simple_table(results, fixes, holds_by_fix)
    log.info("risk: total %.1fs", time.monotonic() - started)

    return {
        "step": "risk",
        "title": "Risk",
        "params": {
            "period_start": period.start,
            "period_end": period.end,
            "fixes": list(fixes),
            "fixes_not_run": list(NOT_RUN),
            "min_emails_month": config.MIN_EMAILS_MONTH,
            "top_n": TOP_N,
            "max_rounds": MAX_ROUNDS,
            "rebuild": rebuild_meta,
            "strongest_fix": best,
            "min_people": config.MIN_PEOPLE,
        },
        "blocks": [
            headline,
            _result(headline),
            simple,
            _means(headline),
            {"id": "risk", "type": "table", "columns": RISK_COLUMNS, "rows": rows},
            {
                "id": "finding_check",
                "type": "table",
                "columns": FINDING_COLUMNS,
                "rows": check_rows,
            },
            {"id": "limits", "type": "text", "template": LIMITS_TEMPLATE, "cells": {}},
            _short(headline),
        ],
    }


def run() -> int:
    started = time.monotonic()
    work, private = config.work_dir(), config.private_dir()
    tables = WorkTables(*(pd.read_parquet(work / f"{n}.parquet") for n in TABLE_NAMES))
    persons = pd.read_parquet(private / "persons.parquet")
    analyze_json = json.loads((work / "report" / "analyze.json").read_text())
    result = assess(tables, persons, analyze_json)
    out = work / "report" / "risk.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
    log.info("risk: wrote %s in %.1fs", out.name, time.monotonic() - started)
    return 0


def main(argv: list[str] | None = None) -> int:
    started = time.perf_counter()
    try:
        run()
        findings, _ = leakscan.scan_paths([config.work_dir()])
    except Exception as exc:
        print(f"risk: failed ({type(exc).__name__})", file=sys.stderr)
        return 1
    if findings:
        print(
            f"risk: leak scan found {len(findings)} problem(s) in the work folder", file=sys.stderr
        )
        return 1
    print(f"risk: done in {time.perf_counter() - started:.1f} s", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
