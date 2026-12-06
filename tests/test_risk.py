import json
import os
import re
import subprocess
import sys

import pandas as pd
import pytest

from enron_net import analyze, config, risk, risk_finding
from enron_net.analyze import TABLE_NAMES, Period
from enron_net.risk import apply_fix, assess, release, run_attacks
from helpers import ROOT
from risk_helpers import (
    analyze_json,
    block_by_id,
    build,
    check_block,
    code,
    comparisons,
    dump,
    generate,
    persons_for,
    stub_compare,
    ts,
)

P = Period("2001-01", "2001-03")
HEX16 = re.compile(r"\b[0-9a-f]{16}\b")


def attacked(mails, fix="none", period=P):
    tables = build(mails)
    rel = release(apply_fix(tables, fix))
    people = sorted(set(rel["sender_person"]) | set(rel["recipient_person"]))
    labels = risk.labels_from_key(persons_for(["a", "b", "c", "d", "e"]), people)
    return run_attacks(rel, labels, period)


def k_of(out, attack, name):
    return int(out[attack].k[code(name)])


def test_exact_time_unique_second_and_day_ties():
    mails = [
        (1, "2001-01-05 10:00:01", "a", ["x"]),
        (2, "2001-01-05 11:00:02", "b", ["x"]),
        (3, "2001-01-05 12:00:03", "c", ["x"]),
    ]
    out = attacked(mails)
    assert k_of(out, "exact_time", "a") == 1 and out["exact_time"].ok[code("a")]
    out = attacked(mails, "day")
    assert k_of(out, "exact_time", "a") == 3


def test_exact_time_two_senders_same_day_and_recipient_count():
    mails = [
        (1, "2001-01-05 10:00:01", "a", ["x", "y"]),
        (2, "2001-01-05 11:00:02", "b", ["x", "y"]),
        (3, "2001-01-06 11:00:02", "c", ["x"]),
    ]
    out = attacked(mails, "day")
    assert k_of(out, "exact_time", "a") == 2 == k_of(out, "exact_time", "b")
    assert k_of(out, "exact_time", "c") == 1


def test_exact_time_identifies_receiver_only():
    mails = [(1, "2001-01-05 10:00:01", "a", ["r"]), (2, "2001-01-06 10:00:01", "a", ["s"])]
    out = attacked(mails)
    assert k_of(out, "exact_time", "r") == 1 and k_of(out, "exact_time", "s") == 1
    assert out["exact_time"].ok[code("r")]


def test_monthly_pattern_identical_and_distinct():
    mails = [
        (1, "2001-01-05 10:00:00", "a", ["x"]),
        (2, "2001-01-06 10:00:00", "b", ["x"]),
        (3, "2001-02-06 10:00:00", "c", ["x"]),
        (4, "2001-02-07 10:00:00", "c", ["x"]),
    ]
    out = attacked(mails)
    assert k_of(out, "monthly_pattern", "a") == 2 == k_of(out, "monthly_pattern", "b")
    assert k_of(out, "monthly_pattern", "c") == 1


def test_rebuild_path_and_two_components():
    mails = [(1, "2001-01-05 10:00:00", "a", ["b"]), (2, "2001-01-06 10:00:00", "c", ["b"])]
    out = attacked(mails)
    assert k_of(out, "rebuild_match", "a") == 2 == k_of(out, "rebuild_match", "c")
    assert k_of(out, "rebuild_match", "b") == 1
    assert out["rebuild_match"].converged

    twin = [
        (1, "2001-01-05 10:00:00", "a", ["b"]),
        (2, "2001-01-05 10:00:00", "c", ["d"]),
    ]
    out = attacked(twin)
    assert all(k_of(out, "rebuild_match", n) >= 2 for n in "abcd")
    assert out["rebuild_match"].converged


def test_rebuild_refines_beyond_monthly_vector():
    mails = [
        (1, "2001-01-05 10:00:00", "a", ["b"]),
        (2, "2001-01-05 10:00:00", "b", ["c"]),
        (3, "2001-01-05 10:00:00", "c", ["d"]),
        (4, "2001-01-05 10:00:00", "d", ["e"]),
    ]
    out = attacked(mails)
    assert k_of(out, "monthly_pattern", "b") == 3
    assert k_of(out, "rebuild_match", "b") == 1


def test_fix_floors_per_unit():
    t = build([(1, "2001-03-15 13:45:10", "a", ["b"])])
    for fix, want in [
        ("hour", "2001-03-15 13:00:00"),
        ("day", "2001-03-15"),
        ("week", "2001-03-12"),
        ("month", "2001-03-01"),
    ]:
        fixed = apply_fix(t, fix)
        assert fixed.network["date_utc"].iloc[0] == ts(want)
        assert fixed.emails["date_utc"].iloc[0] == ts(want)


def test_week_starts_monday_and_can_cross_month():
    t = build([(1, "2001-04-01 09:00:00", "a", ["b"])])
    fixed = apply_fix(t, "week")
    assert fixed.emails["date_utc"].iloc[0] == ts("2001-03-26")
    assert fixed.network["date_utc"].iloc[0].month == 3


def rare_corpus():
    mails, eid = [], 0
    for day in range(1, 11):
        eid += 1
        mails.append((eid, f"2001-01-{day:02d} 10:00:00", "busy", ["other"]))
    eid += 1
    mails.append((eid, "2001-01-20 10:00:00", "rare", ["busy"]))
    for day in range(1, 11):
        eid += 1
        mails.append((eid, f"2001-02-{day:02d} 10:00:00", "other", ["busy"]))
    return build(mails)


def test_suppress_removes_exactly_rare_person_months_in_all_tables():
    t = rare_corpus()
    fixed = apply_fix(t, "suppress")
    rare_sender = code("rare")
    assert rare_sender not in set(fixed.network["sender_person"])
    assert rare_sender not in set(fixed.email_senders["sender_person"])
    kept = set(fixed.emails["email_id"])
    assert kept == set(fixed.email_senders["email_id"]) == set(fixed.email_mailboxes["email_id"])
    assert 11 not in kept and len(kept) == 20
    assert len(fixed.network) == 20
    assert fixed.owners.equals(t.owners)
    both = apply_fix(t, "month+suppress")
    assert (both.network["date_utc"].dt.day == 1).all()
    assert len(both.network) == 20


def test_suppress_counts_before_fix_and_drops_rows_not_merges():
    t = rare_corpus()
    fixed = apply_fix(t, "suppress")
    assert set(fixed.network["recipient_person"]) <= set(t.network["recipient_person"])


def test_compare_unchanged_by_floors_within_month():
    names, mails = generate(n_people=20)
    t = build(mails, owners=names[:10])
    base = stub_compare(t)
    for fix in ("hour", "day", "month"):
        assert stub_compare(apply_fix(t, fix)) == base
    assert stub_compare(apply_fix(t, "suppress")) == stub_compare(apply_fix(t, "month+suppress"))


def test_true_person_always_candidate():
    names, mails = generate(n_people=15)
    t = build(mails)
    persons = persons_for(names)
    people = sorted(set(t.network["sender_person"]) | set(t.network["recipient_person"]))
    labels = risk.labels_from_key(persons, people)
    for fix in risk.FIXES:
        out = run_attacks(release(apply_fix(t, fix)), labels, Period("2000-11", "2001-12"))
        for attack, got in out.items():
            assert all(got.ok.values()), (attack, fix)
            assert all(k >= 1 for k in got.k.values())


def test_release_columns_and_tie_order():
    mails = [
        (1, "2001-01-05 10:00:00", "z", ["a"]),
        (2, "2001-01-05 10:00:00", "m", ["a"]),
        (3, "2001-01-05 10:00:00", "b", ["a"]),
    ]
    rel = release(build(mails))
    assert list(rel.columns) == [
        "date_utc",
        "sender_person",
        "recipient_person",
        "kind",
        "n_recipients",
        "is_mass",
    ]
    assert list(rel["sender_person"]) == sorted(rel["sender_person"])


def make_persons_and_result(salt=""):
    names, mails = generate(n_people=60)
    tables = build(mails, owners=names[:15], salt=salt)
    persons = persons_for(names, salt)
    result = assess(tables, persons, analyze_json(), compare=stub_compare, fixes=risk.FIXES)
    return names, tables, persons, result


def test_deterministic_under_renaming():
    _, _, _, a = make_persons_and_result("")
    _, _, _, b = make_persons_and_result("other-key")
    assert dump(a) == dump(b)


def test_generated_corpus_monotone_and_planted_change():
    _, tables, persons, result = make_persons_and_result()
    rows = {(r[0], r[1]): r for r in block_by_id(result, "risk")["rows"]}
    rate = {f: rows[("exact_time", f)][2]["value"] for f in risk.FIXES}
    assert rate["none"] >= 1 / 60 * 100
    assert rate["none"] >= rate["day"] >= rate["month"]
    assert risk_finding.verdicts(stub_compare(tables))[("sent", "dec")] == "up"
    finding = {r[0]: r for r in check_block(result)["rows"]}
    assert finding["none"][-1] == "yes" and finding["none"][1] == "up"
    assert finding["day"][1:] == finding["none"][1:]


def numbers_outside_cells(node, path="", out=None):
    out = [] if out is None else out
    if isinstance(node, dict):
        if set(node) == {"value", "n_people"}:
            return out
        for k, v in node.items():
            numbers_outside_cells(v, f"{path}/{k}", out)
    elif isinstance(node, list):
        for i, v in enumerate(node):
            numbers_outside_cells(v, f"{path}/{i}", out)
    elif isinstance(node, (int, float)) and not isinstance(node, bool):
        out.append(path)
    return out


def test_every_number_is_a_cell_and_cells_cover_enough_people():
    _, _, _, result = make_persons_and_result()
    blocks = {"blocks": result["blocks"]}
    assert numbers_outside_cells(blocks) == []

    def cells(node):
        if isinstance(node, dict):
            if set(node) == {"value", "n_people"}:
                yield node
            else:
                for v in node.values():
                    yield from cells(v)
        elif isinstance(node, list):
            for v in node:
                yield from cells(v)

    assert all(c["n_people"] >= config.MIN_PEOPLE for c in cells(blocks))
    assert not HEX16.search(json.dumps(result))


def write_world(root, tables, persons):
    work, private = root / "work", root / "private"
    (work / "report").mkdir(parents=True)
    private.mkdir()
    for name in TABLE_NAMES:
        getattr(tables, name).to_parquet(work / f"{name}.parquet")
    (work / "report" / "analyze.json").write_text(json.dumps(analyze_json()))
    persons.to_parquet(private / "persons.parquet")
    pd.DataFrame({"addr_code": ["x"], "address_norm": ["not-an-address"]}).to_parquet(
        private / "lookup.parquet"
    )


def snapshot(root):
    return {str(p.relative_to(root)): p.stat().st_mtime_ns for p in root.rglob("*") if p.is_file()}


def test_run_stage_touches_only_risk_json_and_never_lookup(tmp_path, monkeypatch, capsys, caplog):
    names, mails = generate(n_people=60)
    tables = build(mails, owners=names[:15])
    write_world(tmp_path, tables, persons_for(names))
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setattr(risk, "FIXES", ("none", "day"))
    monkeypatch.setattr(risk, "analyze_compare", stub_compare)
    opened = []
    real = pd.read_parquet
    monkeypatch.setattr(
        pd, "read_parquet", lambda p, *a, **k: (opened.append(str(p)), real(p, *a, **k))[1]
    )
    reports = tmp_path / "reports_dir"
    monkeypatch.setenv("REPORTS_DIR", str(reports))
    before = snapshot(tmp_path)
    caplog.set_level("INFO")
    assert risk.run() == 0
    after = snapshot(tmp_path)
    changed = {k for k in after if before.get(k) != after[k]}
    assert changed == {"work/report/risk.json"}
    assert not reports.exists()
    assert any(p.endswith("persons.parquet") for p in opened)
    assert not any("lookup" in p for p in opened)
    out = capsys.readouterr().out
    text = (tmp_path / "work/report/risk.json").read_text()
    assert not HEX16.search(out + text + caplog.text)
    assert json.loads(text)["title"] == "Risk"


def test_leakscan_passes_on_output(tmp_path, monkeypatch):
    from enron_net import leakscan

    names, mails = generate(n_people=60)
    tables = build(mails, owners=names[:15])
    result = assess(tables, persons_for(names), analyze_json(), compare=stub_compare)
    out = tmp_path / "risk.json"
    out.write_text(json.dumps(result))
    findings, _ = leakscan.scan_paths([out], tmp_path)
    assert findings == []


@pytest.mark.parametrize("seed", ["0", "12345"])
def test_hash_seed_independent(tmp_path, seed):
    script = (
        "import json,sys\n"
        "sys.path.insert(0,'tests')\n"
        "from risk_helpers import *\n"
        "from enron_net.risk import assess, FIXES\n"
        "names,mails=generate(n_people=40)\n"
        "t=build(mails,owners=names[:12])\n"
        "r=assess(t,persons_for(names),analyze_json(),compare=stub_compare,fixes=FIXES)\n"
        "print(dump(r))\n"
    )
    env = {**os.environ, "PYTHONHASHSEED": seed}
    out = subprocess.run(
        [sys.executable, "-c", script], capture_output=True, text=True, env=env, check=True
    ).stdout
    ref = tmp_path / "ref.txt"
    ref.write_text(out)
    env0 = {**os.environ, "PYTHONHASHSEED": "999"}
    other = subprocess.run(
        [sys.executable, "-c", script], capture_output=True, text=True, env=env0, check=True
    ).stdout
    assert out == other


def test_baseline_reads_evidence_table_and_holds_rules():
    base = risk_finding.baseline_from_analyze(analyze_json())
    assert base[("sent", "dec")] == "up" and base[("outside", "apr_jun")] == "none"
    assert len(base) == 16
    same = risk_finding.verdicts(comparisons())
    assert risk_finding.holds(same, base)
    other_dec = risk_finding.verdicts(comparisons("down"))
    assert not risk_finding.holds(other_dec, base)
    early = risk_finding.verdicts(comparisons(top3_jul_sep="up"))
    assert not risk_finding.holds(early, base)
    volume_only = risk_finding.verdicts(comparisons(sent_apr_jun="down"))
    assert risk_finding.holds(volume_only, base)
    assert not risk_finding.holds(risk_finding.verdicts(comparisons(outside_dec="up")), base)


def test_real_compare_matches_analyze_and_shortcuts():
    names, mails = generate(n_people=40, pre=11, post=17)
    tables = build(mails, owners=names)
    doc = analyze.analyze_tables(tables, None, 20)
    base = risk_finding.baseline_from_analyze(doc)
    got = {f: analyze.compare_periods(apply_fix(tables, f), 20) for f in risk.KNOWN_FIXES}
    assert risk_finding.verdicts(got["none"]) == base
    for fix in ("hour", "day", "month"):
        assert got[fix] == got["none"]
    assert got["month+suppress"] == got["suppress"]
    result = assess(tables, persons_for(names), doc, fixes=("none", "day", "suppress"))
    rows = {r[0]: r for r in check_block(result)["rows"]}
    assert rows["none"][-1] == "yes" and rows["day"][1:] == rows["none"][1:]


def test_missing_baseline_raises():
    names, mails = generate(n_people=20)
    tables = build(mails, owners=names[:10])
    bad = analyze_json()
    bad["blocks"] = []
    with pytest.raises(ValueError, match="lacks"):
        assess(tables, persons_for(names), bad, compare=stub_compare, fixes=("none",))


def test_warns_when_unfixed_finding_differs_from_analyze(caplog):
    names, mails = generate(n_people=20)
    tables = build(mails, owners=names[:10])
    caplog.set_level("WARNING")
    assess(
        tables,
        persons_for(names),
        analyze_json(dec_sent="down"),
        compare=stub_compare,
        fixes=("none",),
    )
    assert "differs from analyze.json" in caplog.text


def test_suppress_rare_only_as_recipient_drops_rows_but_keeps_sender_emails():
    mails = [(i, f"2001-01-{i:02d} 10:00:00", "busy", ["other"]) for i in range(1, 12)] + [
        (12, "2001-01-20 10:00:00", "busy", ["rare"])
    ]
    mails += [(100 + i, f"2001-01-{i:02d} 11:00:00", "other", ["busy"]) for i in range(1, 12)]
    t = build(mails)
    fixed = apply_fix(t, "suppress")
    assert code("rare") not in set(fixed.network["recipient_person"])
    assert len(fixed.network) == len(t.network) - 1
    assert 12 in set(fixed.emails["email_id"])
    assert set(fixed.emails["email_id"]) == set(t.emails["email_id"])


def test_suppress_counts_before_the_time_fix():
    mails = [(i, f"2001-01-{i:02d} 10:00:00", "a", ["b"]) for i in range(1, 6)]
    mails += [(10 + i, f"2001-02-{i:02d} 10:00:00", "a", ["b"]) for i in range(1, 6)]
    t = build(mails)
    assert len(apply_fix(t, "month").network) == 10
    assert len(apply_fix(t, "suppress").network) == 0
    assert len(apply_fix(t, "month+suppress").network) == 0
    week = build(
        [(i, f"2001-01-{i:02d} 10:00:00", "a", ["b"]) for i in range(1, 6)]
        + [(10 + i, f"2001-01-{i + 7:02d} 10:00:00", "a", ["b"]) for i in range(1, 6)]
    )
    assert len(apply_fix(week, "suppress").network) == 10


def test_kept_column_and_headline_use_people_kept():
    _, _, _, result = make_persons_and_result()
    risk_block = block_by_id(result, "risk")
    cols = risk_block["columns"]
    i_all = cols.index("re-identified %")
    i_kept = cols.index("re-identified among people kept %")
    i_removed = cols.index("removed by fix %")
    assert i_kept == i_all + 1
    for row in risk_block["rows"]:
        n = row[i_all]["n_people"]
        removed = row[i_removed]["value"]
        kept = row[i_kept]
        assert kept["n_people"] == round(n * (100 - removed) / 100)
        if kept["n_people"]:
            expect = row[i_all]["value"] * n / kept["n_people"]
            assert kept["value"] == pytest.approx(expect, abs=0.2)
    best = result["params"]["strongest_fix"]
    head = result["blocks"][0]
    rows = [r for r in risk_block["rows"] if r[1] == best]
    assert head["cells"]["all_pct"]["value"] == max(r[i_kept]["value"] for r in rows)
    assert head["cells"]["all_pct"]["n_people"] == rows[0][i_kept]["n_people"]
    assert head["labels"]["best_fix"] == risk.FIX_WORDS[best].lower()
    worst = {
        f: max(r[i_kept]["value"] for r in risk_block["rows"] if r[1] == f) for f in risk.FIXES
    }
    holds = {r[0]: r[-1] for r in block_by_id(result, "finding_check")["rows"]}
    assert holds[best] == "yes"
    assert worst[best] == min(v for f, v in worst.items() if holds[f] == "yes")


def test_headline_reports_removed_share_when_suppression_removes_people():
    mails = [(i, f"2001-01-{i:02d} 10:00:00", "busy", ["other"]) for i in range(1, 12)]
    mails += [(100 + i, f"2001-01-{i:02d} 11:00:00", "other", ["busy"]) for i in range(1, 12)]
    mails += [(200 + i, f"2001-01-{i + 14:02d} 10:00:00", f"r{i}", ["busy"]) for i in range(1, 11)]
    names = ["busy", "other"] + [f"r{i}" for i in range(1, 11)]
    tables = build(mails, owners=names)
    result = assess(
        tables, persons_for(names), analyze_json(), compare=stub_compare,
        fixes=("none", "suppress"),
    )  # fmt: skip
    cols = block_by_id(result, "risk")["columns"]
    rows = [r for r in block_by_id(result, "risk")["rows"] if r[1] == "suppress"]
    i_removed = cols.index("removed by fix %")
    i_kept = cols.index("re-identified among people kept %")
    assert all(r[i_removed]["value"] == pytest.approx(83.3, abs=0.1) for r in rows)
    assert all(r[i_kept]["n_people"] == 2 for r in rows)
    cells = result["blocks"][0]["cells"]
    assert cells["removed_pct"]["value"] == pytest.approx(83.3, abs=0.1)
    assert cells["removed_pct"]["n_people"] == 12
    assert cells["supp_kept"]["n_people"] == 2


def test_headline_numbers_come_from_the_table_and_suppression_can_raise_kept_rate():
    mails = [(i, f"2001-01-{i:02d} 10:00:00", "busy", ["other"]) for i in range(1, 13)]
    mails += [(100 + i, f"2001-01-{i:02d} 11:00:00", "other", ["busy"]) for i in range(1, 12)]
    mails += [(200 + i, f"2001-01-{i + 14:02d} 10:00:00", f"r{i}", ["busy"]) for i in range(1, 11)]
    names = ["busy", "other"] + [f"r{i}" for i in range(1, 11)]
    result = assess(
        build(mails, owners=names), persons_for(names), analyze_json(),
        compare=stub_compare, fixes=("none", "month", "suppress"),
    )  # fmt: skip
    block = block_by_id(result, "risk")
    cols = block["columns"]
    i_kept = cols.index("re-identified among people kept %")
    cell = {(r[0], r[1]): r[i_kept] for r in block["rows"]}
    head = result["blocks"][0]
    worst = {
        f: max(cell[(a, f)]["value"] for a in risk.ATTACKS) for f in ("none", "month", "suppress")
    }
    assert head["cells"]["none_rm"]["value"] == worst["none"]
    assert head["cells"]["month_rm"]["value"] == worst["month"]
    assert head["cells"]["supp_kept"]["value"] == worst["suppress"]
    assert worst["suppress"] >= worst["none"]
    holds = {r[0]: r[-1] for r in block_by_id(result, "finding_check")["rows"]}
    keeps = [f for f in worst if holds[f] == "yes"] or list(worst)
    assert head["cells"]["all_pct"]["value"] == min(worst[f] for f in keeps)
    assert "best fix that keeps the finding" in head["template"]
    assert "No fix we tested makes the coded network safe" in head["template"]
    assert "only removing" not in head["template"]
    assert ("easier" in head["labels"]["supp_clause"]) == (worst["suppress"] > worst["none"])
    gap = worst["month"] - worst["none"]
    assert head["labels"]["time_verb"] == (
        "barely changes" if abs(gap) < risk.TIME_TOLERANCE else "reduces" if gap < 0 else "raises"
    )
    assert "{param:min_people}" in head["template"]
    assert result["params"]["min_people"] == config.MIN_PEOPLE
    assert "safe to release" not in head["template"]
    assert "every number about people covers at least {param:min_people} people" in " ".join(
        head["template"].split()
    )


def test_headline_wording_follows_the_numbers():
    mails = [(i, f"2001-01-{i:02d} 10:00:00", "busy", ["other"]) for i in range(1, 13)]
    mails += [(100 + i, f"2001-01-{i:02d} 11:00:00", "other", ["busy"]) for i in range(1, 12)]
    names = ["busy", "other"]
    result = assess(
        build(mails, owners=names), persons_for(names), analyze_json(),
        compare=stub_compare, fixes=("none", "month", "suppress"),
    )  # fmt: skip
    labels = result["blocks"][0]["labels"]
    cells = result["blocks"][0]["cells"]
    assert cells["supp_kept"]["value"] <= cells["none_rm"]["value"]
    assert labels["supp_clause"] != "and makes the rest easier to re-identify"
    assert labels["time_verb"] == "barely changes"


def test_time_verb_reduce_when_rate_drops(monkeypatch):
    monkeypatch.setattr(risk, "TIME_TOLERANCE", -1.0)
    names, mails = generate(n_people=25)
    result = assess(
        build(mails, owners=names), persons_for(names), analyze_json(),
        compare=stub_compare, fixes=("none", "month", "suppress"),
    )  # fmt: skip
    cells = result["blocks"][0]["cells"]
    verb = result["blocks"][0]["labels"]["time_verb"]
    a, b = cells["none_rm"]["value"], cells["month_rm"]["value"]
    assert verb == ("reduces" if b < a else "raises")


@pytest.mark.parametrize(
    ("reid", "n", "label"),
    [
        (49, 50, "80-100%"),
        (50, 50, "80-100%"),
        (39, 50, "60-80%"),
        (40, 50, "80-100%"),
        (0, 50, "0-20%"),
        (9, 50, "0-20%"),
        (10, 50, "20-40%"),
        (129, 129, "90-100%"),
        (116, 129, "80-90%"),
        (117, 129, "90-100%"),
        (5, 15, "0-100%"),
        (15, 15, "0-100%"),
        (10, 40, "25-50%"),
    ],
)
def test_band_label(reid, n, label):
    assert risk.band_label(reid, n) == label


def test_band_width_needs_ten_people_per_band():
    assert risk.band_width(50) == 20
    assert risk.band_width(129) == 10
    assert risk.band_width(40) == 25
    assert risk.band_width(20) == 50
    assert risk.band_width(19) == 100


def test_table_and_headline_publish_bands_only():
    from enron_net import report

    _, _, _, result = make_persons_and_result()
    block = block_by_id(result, "risk")
    cols = block["columns"]
    for name in ("most active re-identified %", "owners re-identified %"):
        i = cols.index(name)
        assert all(r[i] in risk.all_band_labels() or r[i] == "n/a" for r in block["rows"])
    head = result["blocks"][0]
    assert head["labels"]["top_band"] in risk.all_band_labels()
    assert "top_pct" not in head["cells"]
    report.validate_step(result)


def test_plain_table_and_short_sentence():
    from enron_net import report

    _, _, _, result = make_persons_and_result()
    simple = block_by_id(result, "risk_simple")
    assert simple["columns"] == risk.SIMPLE_COLUMNS
    assert [r[0] for r in simple["rows"]][0] == "None"
    assert all(
        isinstance(r[1]["value"], int) and isinstance(r[2]["value"], int) for r in simple["rows"]
    )
    assert len(simple["rows"]) == len(risk.FIXES)
    assert all(r[3] in ("yes", "no") for r in simple["rows"])
    result_ = block_by_id(result, "risk_result")
    assert result_["template"].startswith("**Result:** Codes alone do not protect people here.")
    means = block_by_id(result, "risk_means")["template"]
    assert means.startswith("- Rounding times") and "If the key leaks" in means
    short = block_by_id(result, "short_risk")
    assert short["template"].startswith("**Privacy.** We replaced every person with a code.")
    assert short["cells"]["ten"]["value"] == 10 and 0 <= short["cells"]["in_ten"]["value"] <= 10
    report.validate_step(result)


def test_section_four_in_the_report():
    from enron_net import report

    _, _, _, result = make_persons_and_result()
    docs = {s: None for s in report.schema.REPORT_JSON_STEPS} | {"risk": result}
    sec = report.build(docs, ROOT / "unused")[0].split("## 4.")[1].split("## 5.")[0]
    order = ["**Result:** Codes alone", "**How we tested**", "1. Match exact sending times.",
             "3. Rebuild the network from the public emails", "| Fix we tried |",
             "**What this means**",
             "- If the key leaks, all codes can be reversed."]  # fmt: skip
    pos = [sec.index(x) for x in order]
    assert pos == sorted(pos)
    assert "| None |" in sec and "| Month + hide few-email people |" in sec
    assert re.search(r"about \d+ in 10 people can still be recognised", sec)
    assert "Detailed" not in sec and "re-identified %" not in sec
