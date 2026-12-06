import json
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import cast

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from . import codes, config, keys, leakscan, schema
from . import identity_xto as xto
from .identity_core import AddrInfo, Resolution, person_keys, resolve
from .identity_names import address_name, exact_display, is_one_word, name_key
from .identity_xto import XTest, evaluate, extra_names, pairings

JOIN_RULES = ("same_name", "name_variant", "first_last", "exchange", "lotus")
UNCLEAR_REASONS = ("two_people", "same_email", "chain")
LINK_RULES = ("name", "activity", "none")
BUCKETS = (("1", 1, 1), ("2", 2, 2), ("3-5", 3, 5), ("6+", 6, 10**9))
ARROW = {
    "code": pa.string(), "str": pa.string(), "int": pa.int64(), "bool": pa.bool_(),
    "ts": pa.timestamp("s", tz="UTC"),
}  # fmt: skip


def _read(folder: Path, name: str) -> pd.DataFrame:
    return pq.read_table(folder / name).to_pandas()


def _write(df: pd.DataFrame, name: str, folder: Path) -> None:
    spec = schema.BY_NAME[name]
    arrow_schema = pa.schema([(c, ARROW[t]) for c, t in spec.columns])
    df = df.loc[:, [c for c, _ in spec.columns]].copy()
    if df.empty:
        for c, t in spec.columns:
            if t in ("code", "str"):
                df[c] = df[c].astype(object)
    table = pa.Table.from_pandas(df, schema=arrow_schema, preserve_index=False, safe=True)
    folder.mkdir(parents=True, exist_ok=True)
    pq.write_table(table, folder / name)


def _most_common(names) -> str | None:
    counts = Counter(names)
    return min(counts, key=lambda n: (-counts[n], n)) if counts else None


def build_infos(
    lookup: pd.DataFrame, xfrom: dict[str, list[str]], extras: dict[str, list[str]]
) -> dict[str, AddrInfo]:
    infos: dict[str, AddrInfo] = {}
    for code, rows in lookup.sort_values(["address_norm", "source_field"]).groupby("addr_code"):
        norm, kind = rows["address_norm"].iloc[0], rows["addr_kind"].iloc[0]
        displays = [d for d in rows["display_name"] if isinstance(d, str) and d.strip()]
        all_names = [*displays, *xfrom.get(str(code), []), *extras.get(str(code), [])]
        names = sorted({n for n in map(name_key, all_names) if n})
        infos[str(code)] = AddrInfo(
            norm=norm,
            kind=kind,
            own=address_name(norm, kind),
            displays=frozenset(exact_display(d) for d in displays),
            names=tuple(names),
            one_word=tuple(
                sorted({" ".join(n.lower().split()) for n in all_names if is_one_word(n)})
            ),
        )
    return infos


def _xfrom_names(xnames: pd.DataFrame, messages: pd.DataFrame, known: set[str]):
    x = xnames[xnames["field"] == "x_from"].merge(
        messages[["msg_id", "sender_addr_code"]], on="msg_id"
    )
    per: dict[str, list[str]] = defaultdict(list)
    for code, raw in zip(x["sender_addr_code"], x["raw_value"], strict=True):
        if isinstance(code, str) and code in known and isinstance(raw, str):
            per[code].append(raw.partition("<")[0].strip())
    return {c: [m] for c, v in per.items() if (m := _most_common(v))}


def _email_sets(emails: pd.DataFrame, email_recipients: pd.DataFrame) -> dict[int, set[str]]:
    sets: dict[int, set[str]] = defaultdict(set)
    for eid, code in zip(emails["email_id"], emails["sender_addr_code"], strict=True):
        sets[eid].add(code)
    for eid, code in zip(email_recipients["email_id"], email_recipients["addr_code"], strict=True):
        sets[eid].add(code)
    return sets


def _message_sets(messages: pd.DataFrame, recipients: pd.DataFrame) -> list[set[str]]:
    sets: dict[int, set[str]] = defaultdict(set)
    for mid, code in zip(messages["msg_id"], messages["sender_addr_code"], strict=True):
        if isinstance(code, str):
            sets[mid].add(code)
    for mid, code in zip(recipients["msg_id"], recipients["addr_code"], strict=True):
        if isinstance(code, str):
            sets[mid].add(code)
    return list(sets.values())


def _person_index(res: Resolution) -> dict[str, int]:
    return {c: i for i, g in enumerate(res.groups) for c in g}


def link_owners(
    mailboxes: pd.DataFrame,
    messages: pd.DataFrame,
    recipients: pd.DataFrame,
    infos: dict[str, AddrInfo],
    res: Resolution,
) -> list[tuple[str, str, int | None, str]]:
    gid = _person_index(res)
    pairs = pd.concat(
        [
            messages.loc[:, ["msg_id", "sender_addr_code"]].rename(
                columns={"sender_addr_code": "addr"}
            ),
            recipients.loc[:, ["msg_id", "addr_code"]].rename(columns={"addr_code": "addr"}),
        ]
    ).dropna()
    pairs["person"] = pd.Series(pairs["addr"]).map(gid)
    pairs = pairs.dropna(subset=["person"]).drop_duplicates(["msg_id", "person"])
    pairs = pairs.merge(messages[["msg_id", "mailbox_code"]], on="msg_id")
    counts: dict[str, Counter[int]] = defaultdict(Counter)
    for mbx, person, n in (
        pairs.groupby(["mailbox_code", "person"]).size().reset_index().itertuples(index=False)
    ):
        counts[mbx][int(person)] = int(n)
    totals = messages.groupby("mailbox_code").size().to_dict()
    keys_of = [person_keys(infos, g) for g in res.groups]

    out = []
    boxes = mailboxes.sort_values(["mailbox_path", "mailbox_code"]).drop_duplicates("mailbox_code")
    for path, mbx in zip(boxes["mailbox_path"], boxes["mailbox_code"], strict=True):
        c = counts.get(mbx, Counter())
        ranked = sorted(c.items(), key=lambda kv: (-kv[1], kv[0]))
        owner, rule = None, "none"
        folder = path.rstrip("/").split("/")[-1].lower()
        surname, _, initial = folder.rpartition("-")
        floor = totals.get(mbx, 0)
        named = [
            (p, n)
            for p, n in ranked
            if 2 * n >= floor
            and surname
            and initial
            and any(k.rpartition(" ")[2] == surname and k.startswith(initial) for k in keys_of[p])
        ]
        if len(named) == 1 or (len(named) > 1 and named[0][1] > named[1][1]):
            owner, rule = named[0][0], "name"
        elif ranked:
            c1, c2 = ranked[0][1], ranked[1][1] if len(ranked) > 1 else 0
            if 2 * c1 >= totals.get(mbx, 0) and c1 >= 2 * c2 and c1 > c2:
                owner, rule = ranked[0][0], "activity"
        out.append((path, mbx, owner, rule))
    return out


def build_network(emails, email_recipients, gid, person_code_of):
    e = emails[emails["category"] != "outside_only"]
    r = email_recipients.merge(e[["email_id"]], on="email_id")
    r = r.assign(
        recipient=r["addr_code"].map(gid),
        rank=(r["kind"] != "to").astype(int),
        order=range(len(r)),
    )
    r = r.sort_values(["email_id", "rank", "order"]).drop_duplicates(["email_id", "recipient"])
    r = r.merge(
        e[["email_id", "date_utc", "sender_addr_code", "n_recipients", "is_mass"]], on="email_id"
    )
    r["sender"] = r["sender_addr_code"].map(gid)
    selfs = r[r["sender"] == r["recipient"]]
    r = r[r["sender"] != r["recipient"]].copy()
    r = r.sort_values(["email_id", "order"])
    net = pd.DataFrame(
        {
            "email_id": r["email_id"],
            "date_utc": r["date_utc"],
            "sender_person": r["sender"].map(person_code_of),
            "recipient_person": r["recipient"].map(person_code_of),
            "kind": r["kind"],
            "n_recipients": r["n_recipients"],
            "is_mass": r["is_mass"],
        }
    )
    return net, selfs


def _cell(value, n):
    return {"value": value, "n_people": int(n)}


def _table(id_, columns, rows, total=None):
    block = {"id": id_, "type": "table", "columns": columns, "rows": rows}
    if total is not None:
        block["total_row"] = total
    return block


def build_report(stats: dict) -> dict:
    gid, res, persons_of = stats["gid"], stats["res"], stats["persons_of"]
    n_persons = len(res.groups)
    blocks = [
        {
            "id": "counts",
            "type": "text",
            "template": "Inside addresses: {inside}; persons: {persons}; one-word names "
            "skipped: {one_word}; self-links dropped: {self_links}; persons linked to 2+ "
            "mailboxes: {multi}.",
            "cells": {
                "inside": _cell(len(gid), n_persons),
                "persons": _cell(n_persons, n_persons),
                "one_word": _cell(
                    len({n for names in stats["one_word"].values() for n in names}),
                    persons_of(stats["one_word"]),
                ),
                "self_links": _cell(stats["self_links"], len(stats["self_link_persons"])),
                "multi": _cell(stats["multi_mailbox"], stats["multi_mailbox"]),
            },
        }
    ]
    rule_rows, total_n, persons_any = [], 0, set()
    for rule in JOIN_RULES:
        addrs = {a for a, r in res.rules.items() if r == rule}
        persons_any |= {gid[a] for a in addrs}
        total_n += len(addrs)
        rule_rows.append([rule, _cell(len(addrs), persons_of(addrs))])
    blocks.append(
        _table("joins", ["Rule", "Joined addresses"], rule_rows,
               ["Total", _cell(total_n, len(persons_any))])
    )  # fmt: skip
    rows, total_n, people = [], 0, set()
    for reason in UNCLEAR_REASONS:
        found = [u for u in res.unclear if u.reason == reason]
        addrs = {a for u in found for a in u.addrs}
        people |= {gid[a] for a in addrs}
        total_n += len(found)
        rows.append([reason, _cell(len(found), persons_of(addrs))])
    blocks.append(
        _table("unclear", ["Reason", "Unclear keys"], rows, ["Total", _cell(total_n, len(people))])
    )
    sizes = Counter(len(g) for g in res.groups)
    rows = []
    for label, lo, hi in BUCKETS:
        persons = sum(n for s, n in sizes.items() if lo <= s <= hi)
        addrs = sum(s * n for s, n in sizes.items() if lo <= s <= hi)
        rows.append([label, _cell(persons, persons), _cell(addrs, persons)])
    blocks.append(
        _table("group_sizes", ["Addresses per person", "Persons", "Addresses"], rows,
               ["Total", _cell(n_persons, n_persons), _cell(len(gid), n_persons)])
    )  # fmt: skip
    rows, linked = [], 0
    for rule in LINK_RULES:
        owners = [o for o in stats["links"] if o[3] == rule]
        who = {o[2] for o in owners if o[2] is not None}
        n_people = len(who) if rule != "none" else len(owners)
        linked += len(owners)
        rows.append([rule, _cell(len(owners), n_people)])
    blocks.append(
        _table("owners", ["Link rule", "Mailboxes"], rows,
               ["Total", _cell(linked, len({o[2] for o in stats["links"] if o[2] is not None}))])
    )  # fmt: skip
    params = {
        "x_to_min_gain": xto.MIN_GAIN_PER_ACTIVE[0] / xto.MIN_GAIN_PER_ACTIVE[1],
        "x_to_max_conflict": xto.MAX_CONFLICT[0] / xto.MAX_CONFLICT[1],
        "x_to_min_emails": xto.MIN_EMAILS,
        "xnames": stats["mode"],
    }
    x: XTest | None = stats["xtest"]
    if x is not None:
        n = persons_of(x.active)
        blocks.append(
            {
                "id": "xto",
                "type": "text",
                "template": "X-To test (people = persons behind the active addresses): active "
                "addresses {active}; extra joined {extra}; distinct address-name pairings "
                "{pairings}; checkable {checkable}; conflicts {conflicts}; gain {gain}; "
                "conflict share {conflict_share}; verdict {verdict}.",
                "cells": {
                    "active": _cell(len(x.active), n),
                    "extra": _cell(x.extra, n),
                    "pairings": _cell(x.pairings, n),
                    "checkable": _cell(x.checkable, n),
                    "conflicts": _cell(x.conflicts, n),
                    "gain": _cell(round(x.gain_ratio, 6), n),
                    "conflict_share": _cell(round(x.conflict_ratio, 6), n),
                },
                "labels": {"verdict": x.verdict},
            }
        )
    return {"step": "identity", "title": "Identity", "params": params, "blocks": blocks}


def run(
    key: bytes | None = None,
    private: Path | None = None,
    work: Path | None = None,
    mode: str | None = None,
) -> dict:
    key = key if key is not None else keys.load_key()
    private = private or config.private_dir()
    work = work or config.work_dir()
    mode = mode or config.XNAMES
    lookup = _read(private, "lookup.parquet")
    mailboxes = _read(private, "mailboxes.parquet")
    xnames = _read(private, "xnames.parquet")
    messages = _read(work, "messages.parquet")
    recipients = _read(work, "recipients.parquet")
    emails = _read(work, "emails.parquet")
    email_recipients = _read(work, "email_recipients.parquet")

    known = set(lookup["addr_code"])
    xfrom = _xfrom_names(xnames, messages, known)
    sets = _message_sets(messages, recipients)
    email_sets = list(_email_sets(emails, email_recipients).values())
    infos = build_infos(lookup, xfrom, {})
    without = resolve(infos, sets)
    xtest, chosen, final_infos = None, without, infos
    if mode != "drop":
        pairs = pairings(xnames, recipients)
        infos_with = build_infos(lookup, xfrom, extra_names(pairs))
        with_ = resolve(infos_with, sets)
        counts = Counter(a for s in email_sets for a in s)
        xtest = evaluate(infos, without, with_, pairs, dict(counts))
        if mode == "keep" or (mode == "test" and xtest.verdict == "keep"):
            chosen, final_infos = with_, infos_with
        if mode != "test":
            xtest = None

    res = chosen
    gid = _person_index(res)
    anchor = [infos[g[0]].norm for g in res.groups]
    person_code = [codes.person_code(key, a) for a in anchor]

    persons = pd.DataFrame(
        [(c, person_code[i], res.rules[c], len(g)) for i, g in enumerate(res.groups) for c in g],
        columns=["addr_code", "person_code", "join_rule", "group_size"],
    )
    persons["address_norm"] = persons["addr_code"].map(lambda c: infos[c].norm)
    persons = persons.sort_values("address_norm")
    _write(persons, "persons.parquet", private)
    unclear = pd.DataFrame(
        [(u.key, len(u.addrs), u.reason) for u in res.unclear],
        columns=["name_key", "n_addresses", "reason"],
    )
    _write(unclear, "unclear.parquet", private)

    links = link_owners(mailboxes, messages, recipients, final_infos, res)
    link_df = pd.DataFrame(
        [(m, person_code[o] if o is not None else None, r) for _p, m, o, r in links],
        columns=["mailbox_code", "person_code", "link_rule"],
    )
    _write(link_df, "owner_links.parquet", private)
    owners = link_df.dropna(subset=["person_code"]).rename(columns={"person_code": "owner_person"})
    _write(owners, "owners.parquet", work)

    senders = emails.loc[:, ["email_id", "sender_addr_code"]].sort_values("email_id")
    missing = set(senders["sender_addr_code"]) - set(gid)
    if missing:
        raise ValueError(f"{len(missing)} email senders are not in the lookup")
    senders = senders.assign(
        sender_person=senders["sender_addr_code"].map(lambda c: person_code[gid[c]])
    )
    _write(senders, "email_senders.parquet", work)

    net, selfs = build_network(emails, email_recipients, gid, lambda i: person_code[int(i)])
    _write(net, "network.parquet", work)

    multi = link_df.dropna(subset=["person_code"]).groupby("person_code").size()
    stats = {
        "gid": gid,
        "res": res,
        "mode": mode,
        "persons_of": lambda addrs: len({gid[a] for a in addrs if a in gid}),
        "one_word": {c: i.one_word for c, i in final_infos.items() if i.one_word},
        "self_links": len(selfs),
        "self_link_persons": set(selfs["recipient"]),
        "multi_mailbox": int(cast(int, (multi >= 2).sum())),
        "links": links,
        "xtest": xtest,
    }
    report = build_report(stats)
    out = work / "report"
    out.mkdir(parents=True, exist_ok=True)
    (out / "identity.json").write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return report


def main(argv: list[str] | None = None) -> int:
    started = time.perf_counter()
    try:
        report = run()
        findings, _ = leakscan.scan_paths([config.work_dir()])
    except keys.KeyFileError as exc:
        print(f"identity: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"identity: failed ({type(exc).__name__})", file=sys.stderr)
        return 1
    if findings:
        print(
            f"identity: leak scan found {len(findings)} problem(s) in the work folder",
            file=sys.stderr,
        )
        return 1
    persons = report["blocks"][0]["cells"]["persons"]["value"]
    print(f"identity: {persons} persons in {time.perf_counter() - started:.1f} s", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
