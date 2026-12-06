from . import config
from .analyze_measures import cell
from .analyze_network import Retention
from .analyze_sent import EARLY, MEASURES, PERIOD_LABEL, PERIODS, VOLUME, Comparison, verdict

LABELS = {"year": "2001", "december": "December 2001"} | {
    f"p_{key}": label for key, label in PERIOD_LABEL.items()
}
CLEAR = ("up", "down")
BEFORE_DEC = (*EARLY, "oct_nov")
DEC_LEAD = "In {p_dec}, after Enron filed for bankruptcy,"


def text_block(block_id: str, template: str, cells: dict | None = None) -> dict:
    return {
        "id": block_id,
        "type": "text",
        "template": template,
        "cells": cells or {},
        "labels": LABELS,
    }


def _join(parts: list[str]) -> str:
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


def _shown(measure: str, value: float | None) -> float:
    if measure == "per_email":
        return round(abs(value or 0), 1)
    whole = int(round(abs(value or 0)))
    return whole if whole or not value else round(abs(value), 1)


def _phrase(c: Comparison, name: str, ranged: bool, subject: str = "owners") -> tuple[str, dict]:
    more = verdict(c) == "up"
    word = "more" if more else "fewer"
    v = f"{{{name}_v}}"
    body = {
        "sent": f"sent about {v} percent {word} emails",
        "per_email": f"wrote to {v} {word} colleagues per email",
        "outside": f"sent {v} points {word} of their mail outside Enron",
        "top3": f"sent {v} points {word} of their mail to their top three colleagues",
    }[c.measure]
    if subject == "short":
        body = {
            "sent": f"owners sent about {v} percent {word} emails",
            "per_email": f"owners wrote to {v} {word} colleagues per email",
            "outside": f"{v} points {word} of their mail went outside Enron",
            "top3": f"{v} points {word} went to their top three colleagues",
        }[c.measure]
    cells = {f"{name}_v": cell(_shown(c.measure, c.value), c.n)}
    if ranged:
        low, high = sorted((_shown(c.measure, c.lo), _shown(c.measure, c.hi)))
        body += f" ({{param:level}}% range {{{name}_a}} to {{{name}_b}})"
        cells |= {f"{name}_a": cell(low, c.n), f"{name}_b": cell(high, c.n)}
    return body, cells


def _of(comps: list[Comparison], period: str) -> list[Comparison]:
    return [c for c in comps if c.period == period]


def _clear(comps: list[Comparison], period: str, volume: bool | None) -> list[Comparison]:
    return [
        c
        for c in _of(comps, period)
        if verdict(c) in CLEAR and (volume is None or (c.measure == VOLUME) == volume)
    ]


def status(comps: list[Comparison], period: str, reliable_only: bool) -> str:
    got = [c for c in _of(comps, period) if not (reliable_only and c.measure == VOLUME)]
    if got and all(verdict(c) == "hidden" for c in got):
        return "hidden"
    return "changed" if any(verdict(c) in CLEAR for c in got) else "none"


def _statuses(comps: list[Comparison]) -> dict[str, str]:
    return {p: status(comps, p, p in EARLY) for p in BEFORE_DEC}


def _clause(period: str, st: str, detail: bool) -> str:
    if st == "hidden":
        gap = (
            " (fewer than {param:min_people} people were present in both periods)" if detail else ""
        )
        return f"{{p_{period}}} could not be checked{gap}"
    return f"{{p_{period}}} showed " + ("a clear change" if st == "changed" else "no change")


def _detail(
    comps: list[Comparison], period: str, lead: str, volume: bool | None
) -> tuple[str, dict]:
    found = _clear(comps, period, volume)
    sentences, cells = [], {}
    for i, c in enumerate(found):
        body, got = _phrase(c, f"{c.measure}_{period}", True)
        sentences.append(f"{lead} owners {body}." if i == 0 else f"They also {body}.")
        cells |= got
    return " ".join(sentences), cells


def headline(comps: list[Comparison]) -> tuple[str, dict]:
    before = _statuses(comps)
    changed = [p for p, st in before.items() if st == "changed"]
    if changed:
        names = _join([f"{{p_{p}}}" for p in changed])
        lead = f"We found a clear change in owners' sent mail before the bankruptcy, in {names}."
    elif all(st == "hidden" for st in before.values()):
        lead = "We could not check owners' sent mail before the bankruptcy."
    else:
        lead = "We found no sign in owners' sent mail that anything changed before the bankruptcy."
    clauses = "; ".join(_clause(p, st, True) for p, st in before.items())
    dec = status(comps, "dec", False)
    if dec == "changed":
        tail = "The only clear change came in {p_dec}." if not changed else "{p_dec} also changed."
    elif dec == "hidden":
        tail = "{p_dec} could not be checked."
    else:
        tail = "{p_dec} showed no clear change either."
    return f"{lead} {clauses}. {tail}", {}


def finding_text(comps: list[Comparison]) -> dict:
    text, cells = headline(comps)
    parts = [text]
    for p in EARLY:
        body, got = _detail(comps, p, f"In {{p_{p}}},", False)
        if body:
            parts.append(body)
            cells |= got
        volume, got = _detail(comps, p, f"In {{p_{p}}},", True)
        if volume:
            parts.append(
                volume + " People's own mailboxes were less complete then "
                "(see the limits section of PRESENTATION.md), so we do not count this as a change."
            )
            cells |= got
    body, got = _detail(comps, "oct_nov", "In {p_oct_nov},", None)
    if body:
        parts.append(body)
        cells |= got
    if status(comps, "oct_nov", False) != "hidden":
        parts.append(
            "Emails sent in {p_oct_nov} may also be shaped by retention, in the opposite "
            "direction: more sent mail was kept then."
        )
    body, got = _detail(comps, "dec", DEC_LEAD, None)
    if body:
        parts.append(body)
        cells |= got
    return text_block("finding_text", " ".join(parts), cells)


def method_text(comps: list[Comparison], ret: list[Retention]) -> dict:
    sizes = sorted({c.n for c in comps if c.n >= config.MIN_PEOPLE})
    lows = [p for p in BEFORE_DEC if status(comps, p, False) == "hidden"]
    if sizes:
        owners = "between {n_min} and {n_max} owners per comparison"
        cells = {"n_min": cell(sizes[0], sizes[0]), "n_max": cell(sizes[-1], sizes[-1])}
    else:
        owners, cells = "fewer than {param:min_people} owners per comparison", {}
    gap = ""
    if lows:
        names = _join([f"{{p_{p}}}" for p in lows])
        gap = (
            f" {names} could not be checked: fewer than {{param:min_people}} people were "
            "present in both periods."
        )
    template = (
        f"Every change is measured within the same owners, {owners}, "
        f"always against {{p_base}}.{gap} "
        "To see how much a result could move, we re-drew the group of owners {param:B} times "
        "and kept the middle {param:level}% of the results: that is the range. The ranges are "
        "not adjusted for making {param:comparisons} comparisons, so about one of the "
        "{param:comparisons} ranges may miss zero by luck alone. People's own mailboxes were "
        "less complete before October and more complete in {p_oct_nov} (see the limits), so the "
        "number of emails is the least reliable measure, and sending fewer emails raises the "
        "share sent to the top three colleagues by itself. Retention in {p_dec} "
        "({r_dec} percent) was close to {p_base} ({r_base} percent), which supports the "
        "December drop being real. Where fewer than {param:min_people} owners could be "
        "compared, the table shows hidden and we draw no conclusion. The "
        "retention share counts every email once, so people who send a lot weigh more, and it "
        "covers more senders than the people compared in the finding."
    )
    cells |= {
        "r_base": cell(round(ret[0].share), ret[0].owners),
        "r_dec": cell(round(ret[4].share), ret[4].owners),
    }
    return text_block("method_text", template, cells)


FRACTIONS = (
    (28, 38, "a third"),
    (45, 55, "half"),
    (60, 72, "two-thirds"),
    (72, 80, "three-quarters"),
)


def _fraction(percent: float) -> str | None:
    return next((f"about {w}" for lo, hi, w in FRACTIONS if lo <= percent < hi), None)


def _bullet(c: Comparison, name: str) -> tuple[str, dict]:
    sign = "+" if verdict(c) == "up" else "-"
    v = f"{{{name}_v}}"
    cells = {f"{name}_v": cell(_shown(c.measure, c.value), c.n)}
    if c.measure == "sent":
        more = verdict(c) == "up"
        words = _fraction(abs(c.value or 0))
        if words:
            return f"sent {words} {'more' if more else 'fewer'} emails", {}
        return f"sent about {v} percent {'more' if more else 'fewer'} emails", cells
    if c.measure == "per_email":
        return f"wrote to {v} {'more' if sign == '+' else 'fewer'} colleagues per email", cells
    if c.measure == "outside":
        part = "a bigger" if sign == "+" else "a smaller"
        return (
            f"sent {part} part of their emails to people outside Enron "
            f"({sign}{v} percentage points)",
            cells,
        )
    word = "more" if sign == "+" else "less"
    return f"wrote {word} to their few closest colleagues ({sign}{v} percentage points)", cells


def _short_changed(comps: list[Comparison]) -> dict:
    found = _clear(comps, "dec", None)
    head = "**What changed in {december}.** "
    if not found:
        none = (
            "We found no clear change."
            if status(comps, "dec", False) == "none"
            else "We could not check it."
        )
        return text_block("short_changed", head + none)
    items, cells = [], {}
    for c in found:
        body, got = _bullet(c, f"{c.measure}_dec")
        items.append(f"- {body}")
        cells |= got
    text = head + "Compared with {p_base}, the same people:\n" + ";\n".join(items) + "."
    return text_block("short_changed", text, cells)


def statement(comps: list[Comparison]) -> tuple[str, dict]:
    before = _statuses(comps)
    changed = [p for p, st in before.items() if st == "changed"]
    hidden = any(st == "hidden" for st in before.values())
    dec = status(comps, "dec", False)
    scope = (
        "In the months we could check before {december} we" if hidden else "Before {december} we"
    )
    if changed:
        names = _join([f"{{p_{p}}}" for p in changed])
        return (
            "Enron's internal communication already showed a clear change before "
            f"{{december}}, in {names}."
        ), {}
    if dec == "changed":
        return (
            f"Enron's internal communication changed only after the bankruptcy. {scope} found "
            "no sign of the collapse in it."
        ), {}
    if dec == "hidden":
        return f"We could not check {{december}}. {scope} found no sign of the collapse.", {}
    lead = "In the months we could check we" if hidden else "We"
    return f"{lead} found no clear change in Enron's internal communication.", {}


def _december_sentence(comps: list[Comparison]) -> tuple[str, dict]:
    found = {c.measure: c for c in _clear(comps, "dec", None)}
    people, went, cells = [], [], {}
    if "sent" in found:
        body, got = _bullet(found["sent"], "sent_dec")
        people.append(body)
        cells |= got
    if "per_email" in found:
        body, got = _bullet(found["per_email"], "per_email_dec")
        people.append(body)
        cells |= got
    ups = [m for m in ("outside", "top3") if m in found and verdict(found[m]) == "up"]
    downs = [m for m in ("outside", "top3") if m in found and verdict(found[m]) == "down"]
    where = {"outside": "outside Enron", "top3": "to their closest colleagues"}
    for word, group in (("more", ups), ("less", downs)):
        if group:
            went.append(f"{word} of what they sent went " + " and ".join(where[m] for m in group))
    clauses = ([f"the same people {_join(people)}"] if people else []) + went
    if not clauses:
        return "", {}
    return "In {december} " + ", and ".join(clauses) + ".", cells


def _short_gap(comps: list[Comparison]) -> list[dict]:
    hidden = [p for p, st in _statuses(comps).items() if st == "hidden"]
    if not hidden:
        return []
    names = _join([f"{{p_{p}}}" for p in hidden])
    ceo = ", the months when the CEO resigned," if "jul_sep" in hidden else ","
    text = (
        f"**One gap.** For {names}{ceo} too few people had enough emails to compare, "
        "so we cannot say anything about " + ("those months." if len(hidden) == 1 else "them.")
    )
    return [text_block("short_gap", text)]


QUESTION_TEMPLATE = (
    "The question we checked: Was there any internal sign of the collapse in network "
    "communication before {december}?"
)
QUESTION = QUESTION_TEMPLATE.format(december=LABELS["december"])


def short_blocks(comps: list[Comparison]) -> list[dict]:
    text, cells = statement(comps)
    extra, more = _december_sentence(comps)
    finding = text_block(
        "short_finding", "**Finding.** " + text + (" " + extra if extra else ""), cells | more
    )
    question = text_block("short_question", f"*{QUESTION_TEMPLATE}*")
    looked = text_block(
        "short_looked",
        "**What we looked at.** Only the emails each person sent: who they wrote to, how many "
        "people each email went to, and whether those people were inside or outside Enron. We "
        "left out received emails, because the collection kept them very unevenly.",
    )
    return [finding, question, _short_changed(comps), looked, *_short_gap(comps)]


def statement_block(comps: list[Comparison]) -> dict:
    text, cells = statement(comps)
    return text_block("finding_statement", f"**{text}**", cells)


MEASURE_ROW = {
    "sent": "How many emails",
    "per_email": "Colleagues per email",
    "outside": "Share sent outside Enron",
    "top3": "Share sent to the three closest colleagues",
}
UNIT_TEXT = {
    "sent": "%",
    "per_email": " colleagues per email",
    "outside": " points",
    "top3": " points",
}


def _found_cell(c: Comparison):
    v = verdict(c)
    if v == "hidden":
        return "can't check"
    if v == "none":
        return "no change"
    sign = "+" if v == "up" else "−"
    u = UNIT_TEXT[c.measure]
    return {
        "template": f"{sign}{{v}}{u} ({sign}{{a}} to {sign}{{b}})",
        "cells": {
            "v": cell(_shown(c.measure, c.value), c.n),
            "a": cell(_shown(c.measure, c.lo), c.n),
            "b": cell(_shown(c.measure, c.hi), c.n),
        },
    }


def found_table(comps: list[Comparison]) -> dict:
    periods = [(k, label) for k, label, _ in PERIODS[1:]]
    rows = [
        [
            MEASURE_ROW[m],
            *(
                _found_cell(next(c for c in comps if c.measure == m and c.period == k))
                for k, _ in periods
            ),
        ]
        for m, _, _ in MEASURES
    ]
    return {
        "id": "found",
        "type": "table",
        "columns": ["Measure", *(label for _, label in periods)],
        "rows": rows,
    }


def sure_text(comps: list[Comparison], ret: list[Retention]) -> dict:
    before = _statuses(comps)
    cells = {
        "r_base": cell(round(ret[0].share), ret[0].owners),
        "r_dec": cell(round(ret[4].share), ret[4].owners),
        "r_apr": cell(round(ret[1].share), ret[1].owners),
    }
    items = []
    dec = status(comps, "dec", False)
    if dec == "changed":
        items.append(
            "- **{december}: sure.** The ranges are far from zero, and people's own mailboxes "
            "were about as complete in {p_dec} as in {p_base}: of the emails they sent that we "
            "can also see in a colleague's mailbox, {r_dec} percent were still in their own "
            "mailbox in {p_dec}, against {r_base} percent in {p_base}."
        )
    else:
        items.append(
            "- **{december}:** we found no clear change, so there is nothing to be sure of."
        )
    none = [p for p, st in before.items() if st == "none"]
    hidden = [p for p, st in before.items() if st == "hidden"]
    changed = [p for p, st in before.items() if st == "changed"]
    parts = []
    if none:
        parts.append('fairly sure of "no change" for ' + _join([f"{{p_{p}}}" for p in none]))
    if changed:
        parts.append("a clear change in " + _join([f"{{p_{p}}}" for p in changed]))
    if hidden:
        parts.append(_join([f"{{p_{p}}}" for p in hidden]) + " unknown")
    items.append("- **Before {december}:** " + "; ".join(parts) + ".")
    dip = _clear(comps, "apr_jun", True)
    if dip:
        body, got = _bullet(dip[0], "sent_dip")
        cells |= got
        items.append(
            f"- **The dip in email numbers in {{p_apr_jun}}** ({body.removeprefix('sent ')}) "
            "is not counted as a change: people's own mailboxes were less complete then "
            "({r_apr} percent of the emails they sent that we can see elsewhere were still in "
            "their own mailbox, against {r_base} percent in {p_base})."
        )
    return text_block("finding_sure", "\n".join(items), cells)


def retention_text(ret: list[Retention]) -> dict:
    names = [f"r_{key}" for key, _, _ in PERIODS]
    parts = [
        f"{{{n}}} percent in {{p_{key}}}" for n, (key, _, _) in zip(names, PERIODS, strict=True)
    ]
    template = (
        "Mailboxes hold only part of what was sent. Of the emails a person sent that we can see "
        "in a colleague's mailbox, how many did the sender still have in their own mailbox? "
        "Answer: "
        + _join(parts)
        + ". So people's own mailboxes are incomplete, and less complete before October. How "
        "many emails and colleagues we count is partly shaped by what was kept. Shares are safer "
        "than counts: they stay about right when some emails are missing, as long as the missing "
        "ones are not special."
    )
    return text_block(
        "retention_text",
        template,
        {n: cell(round(r.share), r.owners) for n, r in zip(names, ret, strict=True)},
    )


def limits_small(comps: list[Comparison]) -> dict:
    sizes = sorted({c.n for c in comps if c.n >= config.MIN_PEOPLE})
    hidden = [p for p in BEFORE_DEC if status(comps, p, False) == "hidden"]
    if sizes:
        text = (
            "- **Small groups.** Each period is compared on {n_min} to {n_max} people (people "
            "with at least {param:min_sent} sent emails in at least half of the months of both "
            "Jan–Mar and the period)"
        )
        cells = {"n_min": cell(sizes[0], sizes[0]), "n_max": cell(sizes[-1], sizes[-1])}
    else:
        text = "- **Small groups.** No period had enough people to compare"
        cells = {}
    if hidden and sizes:
        text += (
            "; for " + _join([f"{{p_{p}}}" for p in hidden]) + " there were too few to say anything"
        )
    return text_block("limits_small", text + ".", cells)
