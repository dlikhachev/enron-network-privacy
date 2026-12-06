import copy
import json
import os
import re
import subprocess
import sys

import pandas as pd
import pytest

from analyze_data import make_tables, write_work
from enron_net import analyze, leakscan, report
from enron_net.report import ReportError
from helpers import ROOT

MONTHS = analyze.month_range("2001-01", "2001-12")


def cell(value, n):
    return {"value": value, "n_people": n}


def both(docs):
    return "\n".join(report.build(docs, ROOT / "unused"))


def doc(blocks, params=None):
    return {"step": "risk", "title": "Risk", "params": params or {}, "blocks": blocks}


def render(blocks, params=None):
    docs: dict[str, dict | None] = {s: None for s in report.schema.REPORT_JSON_STEPS}
    docs["risk"] = doc(blocks, params)
    return both(docs)


def table(rows, total=None, columns=("Group", "Count")):
    block = {"id": "t", "type": "table", "columns": list(columns), "rows": rows}
    if total:
        block["total_row"] = total
    return block


def test_small_cell_is_suppressed_and_ten_is_shown():
    out = render([table([["a", cell(9, 9)], ["b", cell(10, 10)], ["c", cell(57, 12)]])])
    assert "| a | <10 |" in out
    assert "| b | 10 |" in out
    assert "| c | 57 |" in out


def test_small_cell_gap_in_chart(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(report.Figure, "savefig", lambda self, *a, **k: seen.append(self))
    block = {
        "id": "c", "type": "line_chart", "x": "month", "y": "people",
        "months": ["2001-01", "2001-02", "2001-03"],
        "series": [{"label": "people", "cells": [cell(12, 12), cell(5, 9), cell(14, 14)]}],
    }  # fmt: skip
    report.line_chart(block, tmp_path / "c.png")
    ys = seen[0].axes[0].lines[0].get_ydata()
    assert ys[0] == 12 and ys[2] == 14 and ys[1] != ys[1]


def test_bare_number_and_unknown_block_fail():
    with pytest.raises(ReportError, match="bare number"):
        render([table([["a", 5]])])
    with pytest.raises(ReportError, match="bare number"):
        render([{"id": "x", "type": "text", "template": "five", "cells": {}, "labels": {"n": 5}}])
    with pytest.raises(ReportError, match="bare number"):
        render([{"id": "x", "type": "text", "template": "We saw 5 cases", "cells": {}}])
    with pytest.raises(ReportError, match="unknown block"):
        render([{"id": "x", "type": "pie"}])


def test_digit_labels_fail_but_months_pass():
    with pytest.raises(ReportError, match="label"):
        render([table([["12 people", cell(30, 30)]])])
    with pytest.raises(ReportError, match="label"):
        render([table([["a", cell(30, 30)]], columns=("Group 7", "Count"))])
    assert "| 2001-03 | 30 |" in render([table([["2001-03", cell(30, 30)]])])


def test_label_years_limited_to_2000_2002():
    for bad in ("1997-05", "2003-01", "2001-13", "Q5", "1234"):
        with pytest.raises(ReportError, match="label"):
            render([table([[bad, cell(30, 30)]])])
    for good in ("1998-01", "1999-05", "2002-12", "Q4", "2001"):
        assert f"| {good} | 30 |" in render([table([[good, cell(30, 30)]])])


def test_only_exact_bucket_labels_may_carry_digits():
    for good in ("0", "2-4", "50+", "recipients_p99_9", "6+", "3-5", "latin1"):
        shown = report.READABLE.get(good, good)
        assert f"| {shown} | 30 |" in render([table([[good, cell(30, 30)]])])
    for bad in ("537", "a5", "x_999_999", "12+", "recipients_p98", "7-9", "1-1"):
        with pytest.raises(ReportError, match="label"):
            render([table([[bad, cell(30, 30)]])])
    rows = [{"name": "recipients_p50", "cell": cell(3, 30)}, {"name": "537", "cell": cell(3, 30)}]
    with pytest.raises(ReportError, match="label"):
        render([table(rows)])


def test_template_allows_only_the_literal_two_plus():
    ok = {"id": "x", "type": "text", "template": "linked to 2+ mailboxes", "cells": {}}
    assert "linked to 2+ mailboxes" in render([ok])
    for bad in ("9+ people", "12+ people", "32+ people", "3 people"):
        with pytest.raises(ReportError, match="bare number"):
            render([{"id": "x", "type": "text", "template": bad, "cells": {}}])


def test_params_numbers_are_allowed():
    block = {"id": "x", "type": "text", "template": "B is {param:B}", "cells": {}, "labels": {}}
    assert "B is 500" in render([block], {"B": 500})


def test_subtraction_hides_second_smallest_part():
    rows = [["a", cell(4, 6)], ["b", cell(30, 20)], ["c", cell(12, 14)], ["d", cell(25, 18)]]
    out = render([table(rows, ["all", cell(71, 40)])])
    assert "| a | hidden |" in out
    assert "| c | hidden |" in out
    assert "| b | 30 |" in out and "| d | 25 |" in out
    assert "| all | 71 |" in out


def test_two_suppressed_parts_need_no_third_and_no_total_no_subtraction():
    rows = [["a", cell(4, 6)], ["b", cell(3, 5)], ["c", cell(12, 14)]]
    out = render([table(rows, ["all", cell(19, 30)])])
    assert "| c | 12 |" in out
    out = render([table([["a", cell(4, 6)], ["c", cell(12, 14)]])])
    assert "| c | 12 |" in out


def test_differencing_across_columns_is_per_column():
    rows = [["a", cell(4, 6), cell(20, 20)], ["b", cell(9, 20), cell(30, 30)]]
    block = table(rows, ["all", cell(13, 30), cell(50, 30)], columns=("G", "X", "Y"))
    out = render([block])
    assert "| a | hidden | 20 |" in out
    assert "| b | hidden | 30 |" in out


def planted(n_owners=14):
    return make_tables(
        MONTHS,
        n_owners=n_owners,
        seed=7,
        change_month="2001-12",
        sent_after=(10, 12),
        outside_after=0.5,
    )


@pytest.fixture(scope="module")
def work(tmp_path_factory):
    root = tmp_path_factory.mktemp("data")
    write_work(planted(), root / "work")
    (root / "work" / "report").mkdir()
    clean = {"step": "clean", "title": "Noise found", "params": {"T": 100}, "blocks": []}
    (root / "work" / "report" / "clean.json").write_text(json.dumps(clean))
    return root


CODE = "from enron_net import analyze, report; analyze.run(boot=60); raise SystemExit(report.run())"


def run_code(work, reports, hashseed="0", key=None, code=CODE):
    env = {
        **os.environ,
        "DATA_DIR": str(work),
        "REPORTS_DIR": str(reports),
        "PYTHONHASHSEED": hashseed,
    }
    if key:
        env["ENRON_KEY_FILE"] = str(key)
    result = subprocess.run(
        [sys.executable, "-c", code], env=env, cwd=ROOT, capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr[-2000:]


def run_pipeline(work, reports, hashseed="0", key=None):
    run_code(work, reports, hashseed, key)


def read_all(folder):
    return {
        p.relative_to(folder).as_posix(): p.read_bytes()
        for p in sorted(folder.rglob("*"))
        if p.is_file()
    }


def results(work, tmp_path):
    run_pipeline(work, tmp_path)
    return (tmp_path / "PRESENTATION.md").read_text()


def appendix_of(tmp_path):
    return (tmp_path / "APPENDIX.md").read_text()


def test_full_run_is_stable_across_keys_and_hash_seeds(work, tmp_path, throwaway_key):
    other_key = tmp_path / "other.key"
    other_key.write_text("different")
    run_pipeline(work, tmp_path / "r1", "1", throwaway_key)
    first_json = (work / "work" / "report" / "analyze.json").read_bytes()
    run_pipeline(work, tmp_path / "r2", "2", other_key)
    assert (work / "work" / "report" / "analyze.json").read_bytes() == first_json
    one, two = read_all(tmp_path / "r1"), read_all(tmp_path / "r2")
    assert one == two
    assert set(one) == {"PRESENTATION.md", "APPENDIX.md", "figures/network.png"}


def test_results_have_the_seven_sections_in_order(work, tmp_path):
    text = results(work, tmp_path)
    heads = re.findall(r"^## (.*)$", text, flags=re.M)
    assert heads[:7] == [
        "1. In short",
        "2. The communication network in 2001",
        "3. The 2001 finding",
        "4. Can people be recognised?",
        "5. What we found in the raw data and what we did about it",
        "6. Limits",
        "7. Evidence",
    ]
    assert text.rstrip().endswith("All other details: [APPENDIX.md](APPENDIX.md)")
    assert "10. No published number describes fewer than 10 people." in text
    assert "![Colleagues per person (average)](figures/network.png)" in text
    assert not re.search(r"[0-9a-f]{16}", text.split("## 6. Limits")[0])
    for png in (tmp_path / "figures").glob("*.png"):
        assert b"Software" not in png.read_bytes()


def test_in_short_follows_the_approved_layout(work, tmp_path):
    text = results(work, tmp_path)
    short = text.split("## 1. In short")[1].split("## 2.")[0]
    leads = re.findall(r"^\*\*(.*?)\.\*\*", short, flags=re.M)
    assert leads == ["Finding", "What changed in December 2001", "What we looked at"]
    assert short.index("**Finding.**") < short.index("*The question we checked:")
    assert short.index("*The question we checked:") < short.index("**What changed")
    assert (
        "**Finding.** Enron's internal communication changed only after the bankruptcy. "
        "Before December 2001 we found no sign of the collapse in it. In December 2001 the same "
        "people sent about" in short
    )
    assert re.search(r"- sent (about [\w-]+|about \d+ percent) fewer emails;", short)
    assert "percentage points)" in short
    assert "How to read" not in short
    assert "Ups and downs follow which mailboxes were collected" in text
    assert "Share of all Enron emails sent outside, % (everyone in the collection" in text
    assert "not comparable with the finding)" in text


def test_section_three_has_the_approved_order_and_small_table(work, tmp_path):
    text = results(work, tmp_path)
    sec = text.split("## 3. The 2001 finding")[1].split("## 4.")[0]
    order = [
        "**Enron's internal communication changed only after the bankruptcy.",
        "*The question we checked: Was there any internal sign of the collapse in network "
        "communication before December 2001?*",
        "**How we measured**",
        "- We compare the same people with themselves.",
        "**What we found**",
        "**How sure we are**",
        "*How to read the numbers:*",
    ]
    positions = [sec.index(x) for x in order]
    assert positions == sorted(positions)
    assert "| Measure | Apr–Jun 2001 | Jul–Sep 2001 | Oct–Nov 2001 | Dec 2001 |" in sec
    assert "| How many emails |" in sec and re.search(r"−\d+% \(−\d+ to −\d+\)", sec)
    assert "+" in sec and "points (+" in sec
    assert "Lower end of range" not in sec and "re-drew" not in sec
    assert "- **December 2001: sure.**" in sec


def test_numbers_use_thousands_separators():
    assert report.format_value(517401) == "517,401"
    assert report.format_value(1234.5) == "1,234.5"
    assert report.format_value(54.3) == "54.3"
    assert report.format_value(12.0) == "12"
    assert report.format_value(0.0075) == "0.0075"


def test_limits_show_retention_numbers(work, tmp_path):
    text = results(work, tmp_path)
    limits = text.split("## 6. Limits")[1].split("## 7.")[0]
    assert "So people's own mailboxes are incomplete" in limits
    assert "| Jan–Mar 2001 |" in limits and "Also in own mailbox (%)" in limits


def test_evidence_section_holds_only_the_two_detail_tables_and_top_ten(work, tmp_path):
    text = results(work, tmp_path)
    evidence = text.split("## 7. Evidence")[1]
    assert "Lower end of range" in evidence and "Owners compared" in evidence
    assert re.search(r"re-drew the group of owners \d+ times", evidence)
    assert "about one of the 16 ranges may miss zero by luck alone" in evidence
    assert "| Emails sent | Dec 2001 |" in evidence
    assert "Risk: not run" in evidence
    assert evidence.index("Lower end") < evidence.index("### The 10 most important")
    assert "Owners present" not in evidence and "Data read" not in evidence
    assert "copies read" not in evidence and "Whether the December finding" not in evidence
    assert evidence.rstrip().endswith("All other details: [APPENDIX.md](APPENDIX.md)")
    assert text.count("| Emails sent | Dec 2001 |") == 1


def test_risk_table_goes_to_evidence_and_the_rest_of_risk_to_appendix():
    docs: dict[str, dict | None] = {s: None for s in report.schema.REPORT_JSON_STEPS}
    cols = ["attack", "fix"]
    docs["risk"] = {
        "step": "risk", "title": "Risk", "params": {},
        "blocks": [
            {"id": "risk", "type": "table", "columns": cols, "rows": [["none", cell(30, 30)]]},
            {"id": "finding_check", "type": "table", "columns": ["fix", "December: Emails sent"],
             "rows": [["none", "down"]]},
        ],
    }  # fmt: skip
    pres, app = report.build(docs, ROOT / "unused")
    evidence = pres.split("## 7. Evidence")[1]
    assert "Every attack against every fix" in evidence
    assert "Whether the December finding" not in evidence
    assert "Every attack against every fix" not in app
    assert "Whether the December finding" in app


def test_appendix_file_has_the_rest_and_no_evidence_tables(work, tmp_path):
    results(work, tmp_path)
    app = appendix_of(tmp_path)
    assert app.startswith("# Technical appendix\n")
    assert re.findall(r"^## (.*)$", app, flags=re.M) == [
        "Data read", "Noise found", "Identity", "Finding", "Risk"
    ]  # fmt: skip
    assert "Owners present" in app and "not run" in app
    assert "Lower end of range" not in app and "Every attack against every fix" not in app
    assert "The 10 most important assumptions" not in app
    assert "| Emails sent | Dec 2001 |" not in app


def test_no_number_about_fewer_than_ten_owners_in_run(tmp_path):
    write_work(planted(6), tmp_path / "w" / "work")
    run_code(tmp_path / "w", tmp_path / "r")
    text = (tmp_path / "r" / "PRESENTATION.md").read_text()
    row = next(r for r in text.splitlines() if r.startswith("| Emails sent | Dec 2001 |"))
    assert row == "| Emails sent | Dec 2001 | % change | hidden | hidden | hidden | <10 |"
    appendix = (tmp_path / "r" / "APPENDIX.md").read_text()
    assert "could not be checked (fewer than 10 people were present in both periods)" in appendix


def test_reports_have_no_work_codes_and_pass_leak_scan(work, tmp_path):
    run_pipeline(work, tmp_path)
    codes = set()
    for name in ("owners", "email_senders", "network"):
        df = pd.read_parquet(work / "work" / f"{name}.parquet")
        for col in df.columns:
            if col.endswith(("person", "mailbox_code")):
                codes |= set(df[col])
    text = "".join(p.read_text() for p in tmp_path.rglob("*.md"))
    assert not any(c in text for c in codes)
    assert leakscan.run([str(tmp_path / "PRESENTATION.md"), str(tmp_path / "APPENDIX.md")]) == 0


def test_two_runs_identical(work, tmp_path):
    run_pipeline(work, tmp_path / "a")
    run_pipeline(work, tmp_path / "b")
    assert read_all(tmp_path / "a") == read_all(tmp_path / "b")


def test_report_fails_on_bare_number_in_step_file(work, tmp_path):
    run_pipeline(work, tmp_path)
    bad = json.loads((work / "work" / "report" / "analyze.json").read_text())
    report.validate_step(copy.deepcopy(bad))
    next(b for b in bad["blocks"] if b["id"] == "evidence")["rows"][0][3] = 3
    with pytest.raises(ReportError):
        report.validate_step(bad)


def test_chart_has_event_labels_and_every_month_tick():
    months = analyze.month_range("2001-01", "2001-12")
    block = {
        "id": "c", "type": "line_chart", "x": "month", "y": "colleagues_avg", "months": months,
        "series": [{"label": "colleagues_avg", "cells": [cell(6.5, 4000)] * 12}],
        "marks": {"events": True},
    }  # fmt: skip
    ax = report.draw_line_chart(block).axes[0]
    labels = [t.get_text() for t in ax.texts]
    assert {"CEO resigns", "loss reported", "bankruptcy"} <= set(labels)
    assert list(ax.get_xticks()) == list(range(12))
    assert ax.get_ylabel() == "Colleagues per person (average)"


def test_chart_ticks_every_third_month_when_long():
    months = analyze.month_range("2000-01", "2001-12")
    block = {
        "id": "c", "type": "line_chart", "x": "month", "y": "people", "months": months,
        "series": [{"label": "people", "cells": [cell(1, 12)] * 24}],
    }  # fmt: skip
    ax = report.draw_line_chart(block).axes[0]
    assert list(ax.get_xticks()) == list(range(0, 24, 3))


def test_subtraction_hidden_cells_say_hidden_and_legend_is_shown():
    rows = [["a", cell(4, 6)], ["b", cell(30, 20)], ["c", cell(12, 14)], ["d", cell(25, 18)]]
    out = render([table(rows, ["all", cell(71, 40)])])
    assert "| a | hidden |" in out
    assert "| c | hidden |" in out
    assert "| b | 30 |" in out
    assert (
        "*<10: fewer than 10; hidden: fewer than 10 people stand behind the number, or it "
        "was withheld so a small number cannot be found by subtraction*" in out
    )


def test_no_legend_without_marks():
    out = render([table([["a", cell(30, 30)], ["b", cell(40, 40)]])])
    assert "*<10:" not in out


def test_table_with_only_small_cells_has_legend():
    out = render([table([["a", cell(3, 3)], ["b", cell(40, 40)]])])
    assert "| a | <10 |" in out and "*<10: fewer than 10;" in out


def test_monthly_email_table_has_a_header_line():
    from enron_net import clean

    src = (ROOT / "src" / "enron_net" / "clean.py").read_text()
    assert '"Emails kept per month"' in src
    assert len(clean.QUANTILES) > 0


def named(rows):
    return {"id": "x", "type": "table", "columns": ["name", "cell"], "rows": rows}


def raw_docs() -> dict[str, dict | None]:
    def table(block_id, rows, columns=("name", "cell")):
        return {"id": block_id, "type": "table", "columns": list(columns), "rows": rows}

    def n(name, value):
        return [name, cell(value, 150)]

    clean = {
        "step": "clean", "title": "Noise found", "params": {"T": 100},
        "blocks": [
            table(
                "copies",
                [
                    n("copies_read", 1000),
                    n("copies_merged_away", 600),
                    n("emails_after_merge", 400),
                    n("bad_recipients_dropped", 7),
                ],
            ),
            table("exclusions", [n("date_out_of_range", 30), n("no_recipients", 12)]),
            table("rates", [n("mass_share", 0.0075), n("share_seconds_zero", 0.56)]),
        ],
    }  # fmt: skip
    ingest = {
        "step": "ingest", "title": "Data read", "params": {},
        "blocks": [table("fields", [n("bcc", 900)], ("field", "files"))],
    }  # fmt: skip
    identity = {
        "step": "identity", "title": "Identity", "params": {},
        "blocks": [{"id": "counts", "type": "text", "template": "{inside} {persons}",
                    "cells": {"inside": cell(500, 150), "persons": cell(480, 150)}, "labels": {}}],
    }  # fmt: skip
    docs: dict[str, dict | None] = {s: None for s in report.schema.REPORT_JSON_STEPS}
    docs.update(ingest=ingest, clean=clean, identity=identity)
    return docs


def test_raw_data_table_has_numbers_from_the_step_files():
    out = both(raw_docs())
    sec = out.split("## 5.")[1].split("## 6.")[0]
    assert "| What we found | How much | What we did |" in sec
    assert (
        "1,000 copies became 400 different emails; 60% of all copies were repeats of another copy"
        in sec
    )
    assert "| Impossible dates | 30 copies | Left out. |" in sec
    assert "900 files had a Bcc line" in sec and "more than 100 recipients: 0.8% of emails" in sec
    assert (
        "56% of send times end in :00 seconds" in sec and "500 addresses became 480 people" in sec
    )
    assert sec.count("\n| ") == 1 + 9


def test_raw_data_numbers_under_ten_people_are_suppressed():
    docs = raw_docs()
    clean_doc = docs["clean"]
    assert clean_doc is not None
    clean_doc["blocks"][1]["rows"][0][1] = cell(30, 4)
    sec = both(docs).split("## 5.")[1].split("## 6.")[0]
    assert "| Impossible dates | hidden | Left out. |" in sec


def test_appendix_has_plain_labels_one_sentence_per_table_and_top_ten(work, tmp_path):
    docs = raw_docs()
    ingest_doc = docs["ingest"]
    assert ingest_doc is not None
    ingest_doc["blocks"] = [
        {"id": "addresses", "type": "table", "columns": ["class", "senders", "recipients"],
         "rows": [["invalid:no_at", cell(12, 30), cell(40, 30)]]},
        {"id": "dates", "type": "table", "columns": ["status", "messages"],
         "rows": [["out_of_range_before", cell(12, 30)], ["out_of_range_after", cell(15, 30)]]},
    ]  # fmt: skip
    pres, app = report.build(docs, ROOT / "unused")
    text = pres + app
    assert "### The 10 most important assumptions" in pres
    assert "10. No published number describes fewer than 10 people." in pres
    assert "| no @ sign | 12 | 40 |" in app
    assert "| date before 1998 | 12 |" in app and "| date after 2002 | 15 |" in app
    assert (
        "How many dates could be read, and how many fell outside 1998–2002.\n\n| Date check |"
        in app
    )
    assert "invalid:no_at" not in app and "copies read" in app
    assert "docs/" not in text
    assert "Accepted trade-offs" not in text and "| # | Assumption |" not in text


def test_limits_are_plain_bullets_without_assumption_numbers(work, tmp_path):
    text = results(work, tmp_path)
    limits = text.split("## 6. Limits")[1].split("## 7.")[0]
    for head in (
        "Mailboxes are incomplete",
        "The 150 mailboxes",
        "Small groups",
        "Received mail is left out",
        "Some numbers are hidden",
    ):
        assert f"**{head}" in limits
    assert "assumption" not in limits.lower()
    assert re.search(r"Each period is compared on \d+ to \d+ people", limits)


def test_hidden_versus_under_ten_marks():
    out = render([table([["alpha", cell(4, 4)], ["beta", cell(40, 6)], ["gamma", cell(40, 40)]])])
    assert "| alpha | <10 |" in out
    assert "| beta | hidden |" in out and "| gamma | 40 |" in out
    legend = "hidden: fewer than 10 people stand behind the number"
    assert legend in out


def test_template_cells_with_few_people_say_hidden():
    node = {"template": "{v}%", "cells": {"v": cell(40, 6)}}
    assert report.render_template_cell(node) == "hidden"
    assert report.render_template_cell({"template": "{v}%", "cells": {"v": cell(40, 40)}}) == "40%"


def test_identity_and_fix_labels_do_not_leak_across_tables():
    block = {"id": "owners", "type": "table", "columns": ["Link rule", "Mailboxes"],
             "rows": [["name", cell(121, 121)], ["none", cell(19, 19)]]}  # fmt: skip
    check = {"id": "finding_check", "type": "table", "columns": ["fix", "December: Emails sent"],
             "rows": [["none", "down"], ["day", "down"]]}  # fmt: skip
    simple_cols = {"id": "addresses", "type": "table",
                   "columns": ["class", "senders", "recipients"],
                   "rows": [["inside", cell(30, 30), cell(40, 30)]]}  # fmt: skip
    docs: dict[str, dict | None] = {s: None for s in report.schema.REPORT_JSON_STEPS}
    docs["identity"] = {"step": "identity", "title": "Identity", "params": {}, "blocks": [block]}
    docs["risk"] = {"step": "risk", "title": "Risk", "params": {}, "blocks": [check]}
    docs["ingest"] = {"step": "ingest", "title": "Data read", "params": {}, "blocks": [simple_cols]}
    out = both(docs)
    assert "| matched by name | 121 |" in out and "| no owner found | 19 |" in out
    assert "| none (no fix) | down |" in out and "| times rounded to the day | down |" in out
    assert "| Address type | As sender | As recipient |" in out
    assert "| Item | 121 |" not in out


def test_appendix_opener_and_cross_references_point_to_presentation(work, tmp_path):
    results(work, tmp_path)
    app = appendix_of(tmp_path)
    assert app.startswith(
        "# Technical appendix\n\nTechnical details behind [PRESENTATION.md](PRESENTATION.md).\n"
    )
    assert "see the limits" not in app and "in this report" not in app
    assert not re.search(r"^####", app, flags=re.M)
