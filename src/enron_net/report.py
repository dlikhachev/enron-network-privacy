import json
import re
import sys
import time
from pathlib import Path

from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure

from . import clean, config, identity, ingest, leakscan, risk, schema
from .analyze_text import QUESTION
from .report_text import (
    ASSUMPTIONS_TOP,
    HOW_TESTED,
    INTRO,
    LIMITS_FIXED,
    LIMITS_LAST,
    READABLE,
    READABLE_COLUMNS,
    TABLE_COLUMNS,
    TABLE_ROWS,
    WHAT_THIS_MEANS,
)

TITLES = {
    "ingest": "Data read",
    "clean": "Noise found",
    "identity": "Identity",
    "analyze": "Finding",
    "risk": "Risk",
}
BLOCK_TYPES = ("text", "table", "line_chart")
MAX_FIGURES = 2
FIGSIZE = (7.0, 3.5)
DPI = 100
TICK_ALL_MAX = 14
PLACEHOLDER = re.compile(r"\{([^{}]*)\}")
YEARS = "|".join(str(y) for y in range(config.YEAR_MIN, config.YEAR_MAX + 1))
BANDS = "|".join(sorted((re.escape(b) for b in risk.all_band_labels()), key=len, reverse=True))
LABEL_OK = re.compile(
    rf"\b(?:(?:{YEARS})-(?:0[1-9]|1[0-2])|Q[1-4]|{YEARS})\b|(?<![\w-])(?:{BANDS})(?!\w)"
)
ROW_LABELS = frozenset(
    {ingest.bucket_label(*b) for b in ingest.RECIPIENT_BUCKETS}
    | {f"recipients_{name}" for name, _ in clean.QUANTILES}
    | {name for name, _, _ in identity.BUCKETS}
    | {"latin1"}
)
TEMPLATE_DIGITS = "2+"
HEX16 = re.compile(r"(?<![0-9a-fA-F])[0-9a-fA-F]{16}(?![0-9a-fA-F])")
NETWORK_INTRO = (
    "We look at who wrote to whom inside Enron, one calendar month at a time.\n\n"
    "- A **person** is one individual inside Enron, however many email addresses they used.\n"
    "- A **link** joins two people when one of them wrote to the other during the month.\n"
    "- A **monthly network** is all the people and links of one calendar month.\n\n"
    "Mass emails (sent to a very large number of people) are left out. The email collection "
    "is made of the mailboxes that were collected, so the number of people changes from month "
    "to month partly because of what was collected, not only because of what happened at "
    "Enron. The table and chart describe the mailboxes we have, not a change in behaviour; "
    "section 3 has the finding. The outside share in the last column covers all emails from "
    "Enron senders in the collection, not only the sent mail of the people in section 3, so "
    "it cannot be compared with the finding."
)
NETWORK_OUTRO = (
    "Ups and downs follow which mailboxes were collected, not only what happened at Enron."
)
READING_NOTE = (
    "*How to read the numbers:* owners are the people whose mailboxes were collected (most of "
    "the 150 mailboxes could be linked to one person). A "
    '"95% range" is where the true change most likely lies; if it does not include zero, we '
    'call the change clear. "Points" are percentage points: from 20% to 38% is +18 points.'
)
HOW_MEASURED = (
    "**How we measured**\n\n"
    "- We compare the same people with themselves.\n"
    "- January–March 2001 is the starting point.\n"
    "- We look at four things in the emails they sent: how many emails, how many colleagues "
    "per email, how much went outside Enron, and how much went to their 3 closest colleagues."
)


class ReportError(Exception):
    pass


def is_cell(node) -> bool:
    return isinstance(node, dict) and set(node) == {"value", "n_people"}


def is_template_cell(node) -> bool:
    return isinstance(node, dict) and set(node) == {"template", "cells"}


def _check_cell(cell, where: str) -> None:
    value, n = cell["value"], cell["n_people"]
    if value is not None and (isinstance(value, bool) or not isinstance(value, int | float)):
        raise ReportError(f"{where}: cell value is not a number")
    if isinstance(n, bool) or not isinstance(n, int):
        raise ReportError(f"{where}: cell n_people is not an integer")


def _rows(block: dict) -> list[list]:
    return [[r["name"], r["cell"]] if isinstance(r, dict) else r for r in block["rows"]]


def _check_table(block: dict, where: str) -> None:
    for i, row in enumerate(_rows(block)):
        if row and isinstance(row[0], str) and row[0] in ROW_LABELS:
            row = row[1:]
        _check_numbers(row, f"{where}.rows[{i}]")
    for key in ("columns", "total_row", "title"):
        if key in block:
            _check_numbers(block[key], f"{where}.{key}")


def _check_numbers(node, where: str) -> None:
    if is_template_cell(node):
        if re.search(r"\d", PLACEHOLDER.sub("", node["template"])):
            raise ReportError(f"{where}: bare number in cell text")
        _check_numbers(node["cells"], f"{where}.cells")
    elif is_cell(node):
        _check_cell(node, where)
    elif isinstance(node, dict):
        for key, value in node.items():
            _check_numbers(value, f"{where}.{key}")
    elif isinstance(node, list):
        for i, value in enumerate(node):
            _check_numbers(value, f"{where}[{i}]")
    elif isinstance(node, int | float) and not isinstance(node, bool):
        raise ReportError(f"{where}: bare number outside params")
    elif isinstance(node, str) and re.search(r"\d", LABEL_OK.sub("", node)):
        raise ReportError(f"{where}: bare number in label")


def validate_step(doc: dict) -> None:
    for key in ("step", "title", "params", "blocks"):
        if key not in doc:
            raise ReportError(f"{doc.get('step', '?')}: missing {key}")
    for block in doc["blocks"]:
        where = f"{doc['step']}.{block.get('id', '?')}"
        if block.get("type") not in BLOCK_TYPES:
            raise ReportError(f"{where}: unknown block type {block.get('type')!r}")
        if "id" not in block:
            raise ReportError(f"{where}: block has no id")
        if block["type"] == "text":
            bare = PLACEHOLDER.sub("", block["template"]).replace(TEMPLATE_DIGITS, "")
            if re.search(r"\d", bare):
                raise ReportError(f"{where}: bare number in text")
        if block["type"] == "table":
            _check_table(block, where)
            continue
        skip = ("id", "template")
        _check_numbers({k: v for k, v in block.items() if k not in skip}, where)


def format_value(value, decimals: int | None = None) -> str:
    if value is None:
        return "n/a"
    if isinstance(value, int):
        return f"{value:,}"
    if decimals is not None:
        return f"{value:,.{decimals}f}"
    text = f"{value:,.3g}" if 0 < abs(value) < 0.1 else f"{value:,.2f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


HIDDEN_MARK = "hidden"


def small_mark() -> str:
    return f"<{config.MIN_PEOPLE}"


def legend() -> str:
    return (
        f"{small_mark()}: fewer than {config.MIN_PEOPLE}; "
        f"{HIDDEN_MARK}: fewer than {config.MIN_PEOPLE} people stand behind the number, or it "
        "was withheld so a small number cannot be found by subtraction"
    )


def small_value(cell: dict) -> bool:
    return cell["value"] is not None and cell["value"] == cell["n_people"]


def show(cell: dict, hidden: bool = False, decimals: int | None = None) -> str:
    if cell["n_people"] < config.MIN_PEOPLE:
        return small_mark() if small_value(cell) else HIDDEN_MARK
    if hidden:
        return HIDDEN_MARK
    return format_value(cell["value"], decimals)


def _hidden_cells(block: dict) -> set[tuple[int, int]]:
    hidden = {
        (r, c)
        for r, row in enumerate(_rows(block))
        for c, cell in enumerate(row)
        if is_cell(cell) and cell["n_people"] < config.MIN_PEOPLE
    }
    if "total_row" not in block:
        return hidden
    for c in range(1, len(block["columns"])):
        parts = [
            (r, row[c]) for r, row in enumerate(_rows(block)) if c < len(row) and is_cell(row[c])
        ]
        small = [r for r, cell in parts if (r, c) in hidden]
        if len(small) != 1:
            continue
        rest = [(cell["value"], r) for r, cell in parts if (r, c) not in hidden]
        rest = [(v, r) for v, r in rest if v is not None]
        if rest:
            hidden.add((min(rest)[1], c))
    return hidden


def render_template_cell(node: dict) -> str:
    cells = node["cells"]
    if any(c["n_people"] < config.MIN_PEOPLE for c in cells.values()):
        return HIDDEN_MARK
    return PLACEHOLDER.sub(lambda m: format_value(cells[m.group(1)]["value"]), node["template"])


def render_text(block: dict, params: dict) -> str:
    cells, labels = block.get("cells", {}), block.get("labels", {})

    def fill(match):
        name = match.group(1)
        if name.startswith("param:"):
            key = name[6:]
            if key not in params:
                raise ReportError(f"{block['id']}: unknown param {key}")
            return format_value(params[key])
        if name in cells:
            return show(cells[name])
        if name in labels:
            return str(labels[name])
        raise ReportError(f"{block['id']}: unknown placeholder {name}")

    return PLACEHOLDER.sub(fill, block["template"])


def render_table(block: dict) -> str:
    hidden = _hidden_cells(block)
    decimals = block.get("decimals", {})
    lines = [f"### {block['title']}", ""] if block.get("title") else []
    marked = False
    lines += ["| " + " | ".join(block["columns"]) + " |", "|" + "---|" * len(block["columns"])]
    rows = _rows(block)
    if "total_row" in block:
        rows.append(block["total_row"])
    for r, row in enumerate(rows):
        shown = [
            render_template_cell(cell)
            if is_template_cell(cell)
            else show(cell, (r, c) in hidden, decimals.get(str(c)))
            if is_cell(cell)
            else str(cell)
            for c, cell in enumerate(row)
        ]
        marked = marked or any(x in (small_mark(), HIDDEN_MARK) for x in shown)
        lines.append("| " + " | ".join(shown) + " |")
    if marked:
        lines += ["", f"*{legend()}*"]
    return "\n".join(lines)


def _label(key: str) -> str:
    try:
        return config.CHART_LABELS[key]
    except KeyError:
        raise ReportError(f"unknown chart label {key}") from None


def draw_line_chart(block: dict) -> Figure:
    months = block["months"]
    pos = {m: i for i, m in enumerate(months)}
    fig = Figure(figsize=FIGSIZE, dpi=DPI)
    FigureCanvasAgg(fig)
    ax = fig.add_subplot()
    for series in block["series"]:
        ys = [
            float("nan")
            if cell["n_people"] < config.MIN_PEOPLE or cell["value"] is None
            else cell["value"]
            for cell in series["cells"]
        ]
        ax.plot(range(len(months)), ys, label=_label(series["label"]), color="tab:blue", zorder=3)
    marks = block.get("marks", {})
    if marks.get("events"):
        for month, _ in config.EVENTS:
            if month in pos:
                ax.axvline(pos[month], color="0.5", linestyle=":", zorder=1)
                ax.text(
                    pos[month] + 0.15, 0.02, _label(f"event_{month}"),
                    transform=ax.get_xaxis_transform(), rotation=90, va="bottom", ha="left",
                    fontsize=7, color="0.35", zorder=4,
                )  # fmt: skip
    if block.get("from_zero"):
        ax.set_ylim(bottom=0)
    ax.set_xlim(-0.5, len(months) - 0.5)
    step = 1 if len(months) <= TICK_ALL_MAX else 3
    ax.set_xticks(range(0, len(months), step))
    ax.set_xticklabels(months[::step], rotation=45, ha="right", fontsize=7)
    ax.set_xlabel(_label(block["x"]))
    ax.set_ylabel(_label(block["y"]))
    if len(block["series"]) > 1:
        ax.legend(fontsize=7, loc="upper left")
    fig.tight_layout()
    return fig


def line_chart(block: dict, path: Path) -> None:
    fig = draw_line_chart(block)
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, format="png", metadata={"Software": None})


def _load(work: Path) -> dict[str, dict | None]:
    docs = {}
    for step in schema.REPORT_JSON_STEPS:
        path = work / "report" / f"{step}.json"
        docs[step] = json.loads(path.read_text()) if path.exists() else None
    return docs


def _rows_by_name(block: dict) -> dict:
    return {row[0]: row[1:] for row in _rows(block)}


def _named_cell(doc: dict | None, block_id: str, name: str) -> dict | None:
    block = next((b for b in doc["blocks"] if b["id"] == block_id), None) if doc else None
    got = _rows_by_name(block).get(name) if block else None
    return got[0] if got else None


def _fact(docs, step: str, block_id: str, name: str) -> dict | None:
    return _named_cell(docs[step], block_id, name)


def _tcell(template: str, **cells) -> dict | str:
    if any(c is None for c in cells.values()):
        return "not run"
    return {"template": template, "cells": cells}


def _percent(part: dict | None, whole: dict | None, complement: bool = False):
    if part is None or whole is None or not whole["value"]:
        return None
    share = part["value"] / whole["value"]
    value = round(100 * (1 - share if complement else share))
    return {"value": value, "n_people": min(part["n_people"], whole["n_people"])}


def _scaled(c: dict | None, digits: int):
    if c is None:
        return None
    return {"value": round(100 * c["value"], digits), "n_people": c["n_people"]}


def _raw_rows(docs) -> list[list]:
    f = lambda step, block, name: _fact(docs, step, block, name)  # noqa: E731
    read, emails = f("clean", "copies", "copies_read"), f("clean", "copies", "emails_after_merge")
    counts = docs["identity"]
    inside = persons = None
    if counts:
        block = next((b for b in counts["blocks"] if b["id"] == "counts"), None)
        inside = block["cells"].get("inside") if block else None
        persons = block["cells"].get("persons") if block else None
    threshold = docs["clean"]["params"].get("T") if docs["clean"] else None
    rate = f("clean", "rates", "mass_share")
    t_cell = None if threshold is None or rate is None else {
        "value": threshold, "n_people": rate["n_people"]
    }  # fmt: skip
    return [
        [
            "The same email sat in many mailboxes",
            _tcell(
                "{a} copies became {b} different emails; {c}% of all copies were repeats "
                "of another copy",
                a=read,
                b=emails,
                c=_percent(f("clean", "copies", "copies_merged_away"), read),
            ),
            "Merged into one email each.",
        ],
        [
            "Impossible dates",
            _tcell("{a} copies", a=f("clean", "exclusions", "date_out_of_range")),
            "Left out.",
        ],
        [
            "Emails with no recipients",
            _tcell("{a} copies", a=f("clean", "exclusions", "no_recipients")),
            "Left out.",
        ],
        [
            "Bcc repeats Cc",
            _tcell(
                "{a} files had a Bcc line; an early check found it always repeats Cc",
                a=f("ingest", "fields", "bcc"),
            ),
            "Bcc is not read.",
        ],
        [
            "Mass emails (very many recipients)",
            _tcell("more than {t} recipients: {a}% of emails", t=t_cell, a=_scaled(rate, 1)),
            "Marked; the finding is shown without them.",
        ],
        [
            "Send times rounded to the minute",
            _tcell(
                "{a}% of send times end in :00 seconds",
                a=_scaled(f("clean", "rates", "share_seconds_zero"), 0),
            ),
            "The duplicate check also needs the same sender and recipients.",
        ],
        [
            "One person with several addresses",
            _tcell("{a} addresses became {b} people", a=inside, b=persons),
            "Joined only by safe name rules.",
        ],
        [
            "Recipient name lists are unreliable",
            "not counted",
            "Not used.",
        ],
        [
            "Broken or mistyped addresses",
            _tcell("{a} recipient addresses", a=f("clean", "copies", "bad_recipients_dropped")),
            "Left out.",
        ],
    ]


def _raw_section(docs) -> list[str]:
    parts = ["## 5. What we found in the raw data and what we did about it", ""]
    if not any(docs[s] for s in ("ingest", "clean", "identity")):
        return [*parts, "not run", ""]
    table = {
        "id": "raw",
        "type": "table",
        "columns": ["What we found", "How much", "What we did"],
        "rows": _raw_rows(docs),
    }
    return [*parts, render_table(table), ""]


def _readable(block: dict, step: str) -> dict:
    key = (step, block["id"])
    rows_map = READABLE | TABLE_ROWS.get(key, {})
    cols_map = READABLE_COLUMNS | TABLE_COLUMNS.get(key, {})

    def word(x, table):
        return table.get(x, x.replace("_", " ")) if isinstance(x, str) else x

    wide = key == ("risk", "risk")
    rows = [
        [word(r[0], rows_map), *(word(c, rows_map) if wide else c for c in r[1:2]), *r[2:]]
        if len(r) > 1
        else r
        for r in _rows(block)
    ]
    return block | {"rows": rows, "columns": [word(c, cols_map) for c in block["columns"]]}


def _risk_section(docs, figures: Path) -> list[str]:
    doc = docs["risk"]
    parts = ["## 4. Can people be recognised?", ""]
    if not doc:
        return [*parts, "not run", ""]
    one = lambda i: "\n\n".join(_render(b, doc, figures) for b in _blocks(doc, (i,)))  # noqa: E731
    return [*parts, one("risk_result"), "", HOW_TESTED, "", one("risk_simple"), "",
            WHAT_THIS_MEANS, "", one("risk_means"), ""]  # fmt: skip


def _limits_section(docs, figures: Path) -> list[str]:
    parts = ["## 6. Limits", "", *LIMITS_FIXED]
    analyze = docs["analyze"]
    if analyze:
        small = [render_text(b, analyze["params"]) for b in _blocks(analyze, ("limits_small",))]
        parts += small
    parts += [*LIMITS_LAST, ""]
    if analyze:
        for b in _blocks(analyze, ("retention_text",)):
            parts += [render_text(b, analyze["params"]), ""]
        parts += [render_table(b) + "\n" for b in _blocks(analyze, ("retention",))]
    return parts


def _detail(block: dict, doc: dict, step: str, figures: Path) -> list[str]:
    if block["type"] == "table":
        sentence = INTRO.get((step, block["id"]))
        parts = [sentence, ""] if sentence else []
        block = _readable(block, step)
        return [*parts, _render(block, doc, figures), ""]
    return [_render(block, doc, figures), ""]


def _evidence(docs, figures: Path) -> list[str]:
    parts = ["## 7. Evidence", ""]
    for step, ids in EVIDENCE_IDS:
        doc = docs[step]
        if doc is None:
            parts += [f"{TITLES[step]}: not run", ""]
            continue
        for block in _blocks(doc, ids):
            parts += _detail(block, doc, step, figures)
    parts += ["### The 10 most important assumptions", ""]
    parts += [f"{i}. {text}" for i, text in enumerate(ASSUMPTIONS_TOP, 1)]
    parts += ["", APPENDIX_LINK, ""]
    return parts


def _appendix(docs, figures: Path) -> list[str]:
    parts = ["# Technical appendix", "", APPENDIX_OPENER, ""]
    for step in schema.REPORT_JSON_STEPS:
        doc = docs[step]
        parts += [f"## {doc['title'] if doc else TITLES[step]}", ""]
        if doc is None:
            parts += ["not run", ""]
            continue
        skip = MAIN_IDS.get(step, ()) + dict(EVIDENCE_IDS).get(step, ())
        for block in doc["blocks"]:
            if not block["id"].startswith("short_") and block["id"] not in skip:
                parts += _detail(block, doc, step, figures)
    return parts


def _blocks(doc: dict | None, ids: tuple[str, ...]) -> list[dict]:
    return [b for i in ids for b in (doc["blocks"] if doc else []) if b["id"] == i]


def _render(block: dict, doc: dict, figures: Path) -> str:
    if block["type"] == "text":
        return render_text(block, doc["params"])
    if block["type"] == "table":
        return render_table(block)
    name = block.get("figure", block["id"])
    line_chart(block, figures / f"{name}.png")
    return f"![{_label(block['y'])}](figures/{name}.png)"


def _section(title: str, docs, figures: Path, plan, intro: str = "", outro: str = "") -> list[str]:
    parts = [f"## {title}", ""]
    if intro:
        parts += [intro, ""]
    shown = False
    for step, ids in plan:
        doc = docs[step]
        for block in _blocks(doc, ids):
            parts += [_render(block, doc, figures), ""]
            shown = True
    if not shown:
        parts += ["not run", ""]
    elif outro:
        parts += [outro, ""]
    return parts


MAIN_IDS = {
    "analyze": (
        "network",
        "network_chart",
        "finding_statement",
        "found",
        "finding_sure",
        "retention_text",
        "retention",
        "limits_small",
    ),
    "risk": ("risk_result", "risk_simple", "risk_means"),
}


EVIDENCE_IDS = (("analyze", ("evidence", "method_text")), ("risk", ("risk",)))
APPENDIX_OPENER = "Technical details behind [PRESENTATION.md](PRESENTATION.md)."
APPENDIX_LINK = "All other details: [APPENDIX.md](APPENDIX.md)"


def _finding_section(docs, figures: Path) -> list[str]:
    doc = docs["analyze"]
    parts = ["## 3. The 2001 finding", ""]
    if not doc:
        return [*parts, "not run", ""]

    def one(block_id: str) -> str:
        return "\n\n".join(_render(b, doc, figures) for b in _blocks(doc, (block_id,)))

    parts += [one("finding_statement"), "", f"*{QUESTION}*", "", HOW_MEASURED, ""]
    parts += ["**What we found**", "", one("found"), ""]
    parts += ["**How sure we are**", "", one("finding_sure"), "", READING_NOTE, ""]
    return parts


def _short_text(docs: dict[str, dict | None]) -> str:
    paragraphs = [
        render_text(b, doc["params"])
        for step in ("analyze", "risk")
        if (doc := docs[step])
        for b in doc["blocks"]
        if b["id"].startswith("short_")
    ]
    return "\n\n".join(paragraphs) if paragraphs else "The analysis was not run."


def build(docs: dict[str, dict | None], figures: Path) -> tuple[str, str]:
    for doc in docs.values():
        if doc is not None:
            validate_step(doc)
    charts = [b for d in docs.values() if d for b in d["blocks"] if b["type"] == "line_chart"]
    if len(charts) > MAX_FIGURES:
        raise ReportError(f"more than {MAX_FIGURES} figures")
    parts = ["# Results", "", "## 1. In short", "", _short_text(docs), ""]
    parts += _section(
        "2. The communication network in 2001",
        docs,
        figures,
        (("analyze", ("network", "network_chart")),),
        NETWORK_INTRO,
        NETWORK_OUTRO,
    )
    parts += _finding_section(docs, figures)
    parts += _risk_section(docs, figures)
    parts += _raw_section(docs)
    parts += _limits_section(docs, figures)
    parts += _evidence(docs, figures)
    texts = ["\n".join(parts) + "\n", "\n".join(_appendix(docs, figures)) + "\n"]
    if any(HEX16.search(t) for t in texts):
        raise ReportError("a 16-hex code token reached the report")
    return texts[0], texts[1]


def run() -> int:
    out = config.reports_dir()
    out.mkdir(parents=True, exist_ok=True)
    presentation, appendix = build(_load(config.work_dir()), out / "figures")
    (out / "PRESENTATION.md").write_text(presentation)
    (out / "APPENDIX.md").write_text(appendix)
    return 0


def main(argv: list[str] | None = None) -> int:
    started = time.perf_counter()
    try:
        run()
        findings, _ = leakscan.scan_paths([config.reports_dir()])
    except Exception as exc:
        print(f"report: failed ({type(exc).__name__})", file=sys.stderr)
        return 1
    if findings:
        print(
            f"report: leak scan found {len(findings)} problem(s) in the reports folder",
            file=sys.stderr,
        )
        return 1
    print(f"report: done in {time.perf_counter() - started:.1f} s", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
