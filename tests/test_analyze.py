import dataclasses
import math
import time
from typing import Any, cast

import numpy as np
import pandas as pd
import pytest

from analyze_data import clone_owner, hexcode, make_tables, recode, swap_people, tables_from_spec
from enron_net import analyze, analyze_network, analyze_sent, analyze_text, config
from enron_net.analyze_sent import compare_periods, period_values, sent_counts, verdict

MONTHS = analyze.month_range("2001-01", "2001-12")


def burst(prefix, owner, month, n, to, box, **extra):
    return [
        {"id": f"{prefix}{i}", "date": f"{month}-05", "sender": owner, "to": to, "boxes": [box]}
        | extra
        for i in range(n)
    ]


def ids(emails):
    return [e | {"id": i} for i, e in enumerate(emails)]


def hand_world():
    emails = burst("a", "O", "2001-01", 6, ["X"], "mO")
    emails += burst("b", "O", "2001-01", 2, ["X", "Y"], "mO")
    emails += burst("c", "O", "2001-01", 1, ["Y", "Z", "W"], "mO")
    emails += burst("d", "O", "2001-01", 1, ["X", "O"], "mO", category="mixed")
    emails += burst("e", "O", "2001-01", 1, [], "mO")
    emails += burst("m", "O", "2001-01", 1, ["X", "Y", "Z"], "mO", mass=True)
    emails += burst("r", "P", "2001-01", 3, ["O"], "mO")
    return tables_from_spec(ids(emails), {"mO": "O"})


def test_sent_measures_hand_checked():
    counts = sent_counts(hand_world())
    assert counts.elig.sum() == 1
    got = period_values(counts, ["2001-01"])
    assert got["sent"][0] == pytest.approx(math.log(1 + 11))
    assert got["per_email"][0] == pytest.approx(14 / 10)
    assert got["outside"][0] == pytest.approx(1 / 11)
    assert got["top3"][0] == pytest.approx(13 / 14)


def test_received_mail_and_ineligible_months_are_ignored():
    emails = burst("a", "O", "2001-01", 10, ["X"], "mO")
    emails += burst("b", "O", "2001-02", 9, ["X"], "mO")
    emails += burst("r", "P", "2001-02", 30, ["O"], "mO")
    counts = sent_counts(tables_from_spec(ids(emails), {"mO": "O"}))
    assert counts.elig[0].tolist() == [True] + [False] * 11
    assert counts.arrays["sent"][0].tolist() == [10] + [0] * 11


def test_period_presence_needs_half_of_the_months():
    emails = burst("a", "O", "2001-01", 10, ["X"], "mO")
    emails += burst("b", "O", "2001-02", 10, ["X"], "mO")
    emails += burst("c", "O", "2001-10", 10, ["X"], "mO")
    counts = sent_counts(tables_from_spec(ids(emails), {"mO": "O"}))
    months = {key: m for key, _, m in analyze_sent.PERIODS}
    assert analyze_sent.present(counts, months["base"]).tolist() == [True]
    assert analyze_sent.present(counts, months["oct_nov"]).tolist() == [True]
    assert analyze_sent.present(counts, months["apr_jun"]).tolist() == [False]


def cells(comps, measure):
    return {c.period: c for c in comps if c.measure == measure}


def test_planted_december_change_is_found():
    tables = make_tables(
        MONTHS,
        n_owners=25,
        seed=7,
        change_month="2001-12",
        sent_after=(10, 12),
        outside_after=0.5,
    )
    comps = compare_periods(tables)
    assert verdict(cells(comps, "sent")["dec"]) == "down"
    assert verdict(cells(comps, "outside")["dec"]) == "up"
    top3 = cells(comps, "top3")["dec"]
    assert top3.n == 25 and top3.value is not None and top3.value > -5
    assert cells(comps, "sent")["dec"].n == 25
    sent_value = cells(comps, "sent")["dec"].value
    outside_value = cells(comps, "outside")["dec"].value
    assert sent_value is not None and -30 < sent_value < -10
    assert outside_value is not None and 25 < outside_value < 55
    for c in comps:
        if c.period != "dec":
            assert verdict(c) == "none", c


def test_stable_corpus_shows_no_change():
    comps = compare_periods(make_tables(MONTHS, n_owners=25, seed=7))
    assert {verdict(c) for c in comps} == {"none"}
    assert all(c.n == 25 for c in comps)


def test_fewer_than_ten_owners_are_hidden():
    for n_owners, expected in ((9, "hidden"), (10, "none")):
        comps = compare_periods(make_tables(MONTHS, n_owners=n_owners, seed=4))
        assert {verdict(c) for c in comps} == {expected}
        assert {c.n for c in comps} == {n_owners}
        assert all((c.value is None) == (n_owners < config.MIN_PEOPLE) for c in comps)


def test_bootstrap_is_fixed_by_seed():
    tables = make_tables(MONTHS, n_owners=12, seed=1)
    assert compare_periods(tables, 100, 5) == compare_periods(tables, 100, 5)
    assert compare_periods(tables, 100, 5) != compare_periods(tables, 100, 6)


def test_key_independence_and_tied_owners():
    tables = make_tables(
        MONTHS, n_owners=12, change_month="2001-12", sent_after=(10, 12), outside_after=0.5
    )
    first = analyze.analyze_tables(tables, 100, 60, 3)
    for k in range(2):
        assert analyze.analyze_tables(recode(tables, np.random.default_rng(k)), 100, 60, 3) == first
    original, twin = hexcode(0x1000), hexcode(0x7777)
    both = clone_owner(tables, original, twin)
    doc = analyze.analyze_tables(both, 100, 60, 3)
    assert analyze.analyze_tables(swap_people(both, original, twin), 100, 60, 3) == doc
    counts = sent_counts(both)
    rows = np.concatenate(list(counts.arrays.values()), axis=1).tolist()
    assert len({tuple(r) for r in rows}) == len(rows) - 1


def test_network_month_hand_checked():
    emails = [
        {"id": 1, "date": "2001-01-05", "sender": "O", "to": ["X"], "boxes": ["m"]},
        {"id": 2, "date": "2001-01-06", "sender": "O", "to": ["X", "Y"], "boxes": ["m"]},
        {"id": 3, "date": "2001-01-07", "sender": "Y", "to": ["Z"], "boxes": ["m"]},
        {"id": 4, "date": "2001-01-08", "sender": "O", "to": ["O"], "boxes": ["m"]},
        {
            "id": 5,
            "date": "2001-01-09",
            "sender": "O",
            "to": ["X"],
            "boxes": ["m"],
            "category": "mixed",
        },
        {
            "id": 6,
            "date": "2001-01-10",
            "sender": "O",
            "to": ["A", "B"],
            "boxes": ["m"],
            "mass": True,
        },
    ]
    nets = analyze_network.monthly_networks(tables_from_spec(emails, {"m": "O"}))
    jan = nets[0]
    assert (jan.people, jan.links, jan.emails) == (4, 3, 4)
    assert jan.colleagues == 1.5
    assert jan.outside_share == 20.0
    assert nets[1].people == 0 and nets[1].colleagues == 0.0
    assert len(nets) == 12


def test_retention_hand_checked():
    def mail(i, sender, boxes):
        return {"id": i, "date": "2001-01-05", "sender": sender, "to": ["X"], "boxes": boxes}

    emails = [
        mail(1, "O1", ["m1", "m2"]),
        mail(2, "O1", ["m2"]),
        mail(3, "O1", ["m1", "m2"]),
        mail(4, "O2", ["m1"]),
        mail(5, "O2", ["m2"]),
    ]
    got = analyze_network.retention(tables_from_spec(emails, {"m1": "O1", "m2": "O2"}))
    assert got[0] == analyze_network.Retention("Jan–Mar 2001", 2, 4, 50.0)
    assert got[1].emails == 0 and got[1].share == 0.0


def test_document_blocks_and_text_follow_the_evidence():
    tables = make_tables(
        MONTHS, n_owners=25, seed=7, change_month="2001-12", sent_after=(10, 12), outside_after=0.5
    )
    doc = analyze.analyze_tables(tables, 100)
    ids_ = [b["id"] for b in doc["blocks"]]
    assert ids_[:4] == ["short_finding", "short_question", "short_changed", "short_looked"]
    assert {
        "network",
        "network_chart",
        "finding_statement",
        "found",
        "finding_sure",
        "finding_text",
        "evidence",
        "method_text",
    } <= set(ids_)
    evidence = next(b for b in doc["blocks"] if b["id"] == "evidence")
    assert len(evidence["rows"]) == 16
    text = next(b for b in doc["blocks"] if b["id"] == "finding_text")
    assert text["template"].startswith(
        "We found no sign in owners' sent mail that anything changed before the bankruptcy. "
        "{p_apr_jun} showed no change; {p_jul_sep} showed no change; {p_oct_nov} showed no change. "
        "The only clear change came in {p_dec}."
    )
    assert "percent fewer emails" in text["template"]
    assert "points more of their mail outside Enron" in text["template"]
    assert doc["params"]["comparisons"] == 16


def test_text_names_an_early_change_when_there_is_one():
    tables = make_tables(
        MONTHS, n_owners=25, change_month="2001-07", sent_after=(12, 16), outside_after=0.6
    )
    text = next(
        b
        for b in analyze.analyze_tables(tables, 100, 100, 7)["blocks"]
        if b["id"] == "finding_text"
    )
    assert text["template"].startswith(
        "We found a clear change in owners' sent mail before the bankruptcy"
    )


def test_runtime_150_owners():
    tables = make_tables(MONTHS, n_owners=150, sent=(10, 12))
    started = time.perf_counter()
    analyze.analyze_tables(tables, 100)
    assert time.perf_counter() - started < 60


def headline(tables):
    doc = analyze.analyze_tables(tables, 100)
    return next(b for b in doc["blocks"] if b["id"] == "finding_text")["template"]


def test_hidden_period_is_named_not_called_unchanged():
    tables = make_tables(MONTHS, n_owners=25, seed=7)
    keep = {hexcode(0x1000 + i) for i in range(25)}
    emails = tables.emails
    jul_sep = emails["date_utc"].dt.strftime("%Y-%m").isin(["2001-07", "2001-08", "2001-09"])
    ids_ = set(emails.loc[jul_sep, "email_id"])
    senders = tables.email_senders
    drop = set(
        senders.loc[
            senders["email_id"].isin(list(ids_)) & senders["sender_person"].isin(sorted(keep)[:16]),
            "email_id",
        ]
    )
    drop_ids = list(drop)

    def kept(df: pd.DataFrame) -> pd.DataFrame:
        return cast(pd.DataFrame, df[~df["email_id"].isin(drop_ids)])

    thin = type(tables)(
        kept(tables.network),
        kept(emails),
        kept(tables.email_mailboxes),
        tables.owners,
        kept(senders),
    )
    text = headline(thin)
    assert (
        "{p_jul_sep} could not be checked (fewer than {param:min_people} people were present "
        "in both periods)" in text
    )
    assert "{p_apr_jun} showed no change" in text


def test_all_measures_of_a_period_share_one_owner_set():
    tables = make_tables(MONTHS, n_owners=12, seed=4)
    quiet = hexcode(0x1000)
    net = tables.network[tables.network["sender_person"] != quiet]
    comps = compare_periods(dataclasses.replace(tables, network=net))
    assert {c.n for c in comps} == {11}
    by_period = {}
    for c in comps:
        by_period.setdefault(c.period, set()).add(c.n)
    assert all(len(v) == 1 for v in by_period.values())


def test_sent_mail_held_only_elsewhere_does_not_count_for_the_sender():
    emails = burst("a", "O", "2001-01", 10, ["X"], "mO")
    emails += burst("b", "O", "2001-01", 5, ["X"], "mP")
    emails += burst("c", "P", "2001-01", 10, ["X"], "mP")
    counts = sent_counts(tables_from_spec(ids(emails), {"mO": "O", "mP": "P"}))
    assert sorted(counts.arrays["sent"][:, 0].tolist()) == [10, 10]
    assert counts.arrays["all_sent"][:, 0].sum() == 20


def test_false_positive_rate_over_stable_seeds():
    cells_ = [
        c
        for seed in range(12)
        for c in compare_periods(make_tables(MONTHS, n_owners=25, seed=seed))
    ]
    wrong = sum(verdict(c) != "none" for c in cells_)
    assert wrong / len(cells_) <= 0.12


def comp(measure, period, value, lo, hi, n=20):
    return analyze_sent.Comparison(measure, period, value, lo, hi, n)


def quiet(over=None):
    over = over or {}
    out = []
    for m, _, _ in analyze_sent.MEASURES:
        for p, _, _ in analyze_sent.PERIODS[1:]:
            out.append(over.get((m, p), comp(m, p, 0.0, -1.0, 1.0)))
    return out


def blocks(comps):
    return {b["id"]: b for b in analyze_text.short_blocks(comps)}


def test_fraction_wording_rule():
    for percent, words in ((68.4, "two-thirds"), (60, "two-thirds"), (50, "half"), (33, "a third")):
        assert analyze_text._fraction(percent) == f"about {words}"
    assert analyze_text._fraction(14) is None and analyze_text._fraction(90) is None
    comps = quiet({("sent", "dec"): comp("sent", "dec", -68.4, -75.1, -59.9)})
    assert "sent about two-thirds fewer emails" in blocks(comps)["short_changed"]["template"]
    comps = quiet({("sent", "dec"): comp("sent", "dec", -14.0, -20.0, -8.0)})
    changed = blocks(comps)["short_changed"]
    assert "sent about {sent_dec_v} percent fewer emails" in changed["template"]
    assert changed["cells"]["sent_dec_v"]["value"] == 14


def test_bullets_for_outside_and_top_three_with_signs():
    comps = quiet(
        {
            ("outside", "dec"): comp("outside", "dec", 18.1, 6.8, 28.7),
            ("top3", "dec"): comp("top3", "dec", -12.9, -20.0, -4.0),
        }
    )
    t = blocks(comps)["short_changed"]["template"]
    assert (
        "a bigger part of their emails to people outside Enron (+{outside_dec_v} percentage points)"
        in t
    )
    assert "wrote less to their few closest colleagues (-{top3_dec_v} percentage points)" in t


def test_finding_statement_adapts_to_hidden_and_early_changes():
    over = {
        (m, "jul_sep"): comp(m, "jul_sep", None, None, None, 9) for m, _, _ in analyze_sent.MEASURES
    }
    over[("sent", "dec")] = comp("sent", "dec", -68.4, -75.1, -59.9)
    got = blocks(quiet(over))
    assert (
        "In the months we could check before {december} we found no sign"
        in got["short_finding"]["template"]
    )
    assert "the months when the CEO resigned" in got["short_gap"]["template"]
    assert "{p_jul_sep}" in got["short_gap"]["template"]
    clean = blocks(quiet())
    assert "short_gap" not in clean
    changed = blocks(quiet({("sent", "dec"): comp("sent", "dec", -68.4, -75.1, -59.9)}))
    assert (
        "Before {december} we found no sign of the collapse" in changed["short_finding"]["template"]
    )
    assert (
        "We found no clear change in Enron's internal communication."
        in clean["short_finding"]["template"]
    )
    early = blocks(quiet({("outside", "apr_jun"): comp("outside", "apr_jun", 9.0, 3.0, 15.0)}))
    assert (
        "already showed a clear change before {december}, in {p_apr_jun}"
        in early["short_finding"]["template"]
    )


def test_finding_leads_with_december_sentence():
    comps = quiet(
        {
            ("sent", "dec"): comp("sent", "dec", -68.4, -75.1, -59.9),
            ("outside", "dec"): comp("outside", "dec", 18.1, 6.8, 28.7),
            ("top3", "dec"): comp("top3", "dec", 12.9, 4.2, 21.8),
        }
    )
    t = blocks(comps)["short_finding"]["template"]
    assert t.startswith(
        "**Finding.** Enron's internal communication changed only after the bankruptcy. "
    )
    assert (
        "In {december} the same people sent about two-thirds fewer emails, and more of what they "
        "sent went outside Enron and to their closest colleagues."
    ) in t
    one = quiet({("outside", "dec"): comp("outside", "dec", -9.0, -15.0, -3.0)})
    assert "less of what they sent went outside Enron." in blocks(one)["short_finding"]["template"]
    q = blocks(comps)["short_question"]["template"]
    assert q == "*" + analyze_text.QUESTION_TEMPLATE + "*"
    assert analyze_text.QUESTION.endswith("before December 2001?")


def cell_text(c) -> Any:
    return analyze_text._found_cell(c)


def test_found_table_cell_wording_rules():
    assert cell_text(comp("sent", "dec", 0.0, -1.0, 1.0)) == "no change"
    assert cell_text(comp("sent", "dec", None, None, None, 9)) == "can't check"
    down = cell_text(comp("sent", "dec", -68.4, -75.1, -59.9))
    assert down["template"] == "−{v}% (−{a} to −{b})"
    assert [down["cells"][k]["value"] for k in "vab"] == [68, 75, 60]
    up = cell_text(comp("outside", "dec", 18.1, 6.8, 28.7))
    assert up["template"] == "+{v} points (+{a} to +{b})"
    assert [up["cells"][k]["value"] for k in "vab"] == [18, 7, 29]
    small = cell_text(comp("sent", "apr_jun", -13.7, -23.9, -0.5))
    assert small["cells"]["b"]["value"] == 0.5
    table = analyze_text.found_table(quiet())
    assert [r[0] for r in table["rows"]] == list(analyze_text.MEASURE_ROW.values())
    assert table["columns"][1:] == ["Apr–Jun 2001", "Jul–Sep 2001", "Oct–Nov 2001", "Dec 2001"]


def test_how_sure_bullets_follow_the_statuses():
    ret = [analyze_network.Retention("x", 50, 100, 40.0)] * 5
    over = {
        (m, "jul_sep"): comp(m, "jul_sep", None, None, None, 9) for m, _, _ in analyze_sent.MEASURES
    }
    over[("sent", "apr_jun")] = comp("sent", "apr_jun", -13.7, -23.9, -0.5)
    over[("sent", "dec")] = comp("sent", "dec", -68.4, -75.1, -59.9)
    text = analyze_text.sure_text(quiet(over), ret)["template"]
    assert text.count("\n- ") == 2
    assert (
        "**{december}: sure.**" in text
        and 'fairly sure of "no change" for {p_apr_jun} and {p_oct_nov}' in text
    )
    assert "{p_jul_sep} unknown" in text and "The dip in email numbers in {p_apr_jun}" in text
    plain = analyze_text.sure_text(quiet(), ret)["template"]
    assert "dip" not in plain and "nothing to be sure of" in plain


def test_range_that_excludes_zero_is_not_rounded_to_zero():
    assert analyze_text._shown("sent", -0.5) == 0.5
    assert analyze_text._shown("sent", -23.9) == 24
    assert analyze_text._shown("sent", 0.0) == 0
    text = analyze_text.finding_text(
        quiet({("sent", "apr_jun"): comp("sent", "apr_jun", -13.7, -23.9, -0.5)})
    )
    assert text["cells"]["sent_apr_jun_a"]["value"] == 0.5
    assert text["cells"]["sent_apr_jun_b"]["value"] == 24
