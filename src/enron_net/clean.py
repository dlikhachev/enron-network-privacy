import itertools
import json
import sys
import time
from pathlib import Path
from typing import Any, cast

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from . import config, leakscan, schema

USABLE_STATUS = ("ok", "no_offset")
KIND_RANK = {"to": 0, "cc": 1}
QUANTILES = (("p50", 50), ("p90", 90), ("p95", 95), ("p99", 99), ("p99_9", 99.9))
ARROW_TYPES = {
    "code": pa.string(),
    "str": pa.string(),
    "int": pa.int64(),
    "ts": pa.timestamp("s", tz="UTC"),
    "bool": pa.bool_(),
}


def _arrow_schema(name: str) -> pa.Schema:
    spec = schema.BY_NAME[f"{name}.parquet"]
    return pa.schema([(col, ARROW_TYPES[kind]) for col, kind in spec.columns])


def mass_threshold(n_recipients) -> tuple[float, int]:
    values = np.asarray(n_recipients, dtype=float)
    p99 = float(np.percentile(values, 99, method="linear")) if len(values) else 0.0
    threshold = min(config.MASS_THRESHOLDS, key=lambda t: (abs(t - p99), -t))
    return p99, int(threshold)


def _write(frame: pd.DataFrame, name: str, work: Path) -> None:
    target = _arrow_schema(name)
    table = pa.Table.from_pandas(frame[target.names], schema=target, preserve_index=False)
    pq.write_table(table, work / f"{name}.parquet")


def _cell(n, mailboxes) -> dict:
    return {"value": n if isinstance(n, float) else int(n), "n_people": int(mailboxes)}


def _people(copies: pd.DataFrame, mask=None) -> int:
    sub = copies if mask is None else copies.loc[mask]
    return int(cast(int, sub["mailbox_code"].nunique()))


def _empty_frame(columns) -> pd.DataFrame:
    return pd.DataFrame({c: [] for c in columns})


def _rule_b(groups: pd.DataFrame, boxes: Any) -> tuple[int, set]:
    pairs = 0
    involved: set = set()
    buckets = groups.groupby(["sender_tok", "date_utc", "n_to", "n_cc"], sort=False).groups
    for members in buckets.values():
        if len(members) < 2:
            continue
        for a, b in itertools.combinations(members, 2):
            if boxes[a].isdisjoint(boxes[b]):
                pairs += 1
                involved |= boxes[a] | boxes[b]
    return pairs, involved


def run(work: Path | None = None) -> dict:
    work = Path(work) if work else config.work_dir()
    msgs = pq.read_table(work / "messages.parquet").to_pandas()
    recs = pq.read_table(work / "recipients.parquet").to_pandas()
    recs = recs[recs["kind"].isin(KIND_RANK)]

    reason = pd.Series(pd.NA, index=msgs.index, dtype="object")
    bad_date = ~msgs["date_status"].isin(USABLE_STATUS) | msgs["date_utc"].isna()
    reason[bad_date] = "date_" + msgs.loc[bad_date, "date_status"].where(
        ~msgs.loc[bad_date, "date_status"].isin(USABLE_STATUS), "null"
    )
    sender_ok = (
        msgs["sender_valid"].fillna(False).astype(bool)
        & np.where(msgs["sender_is_inside"], msgs["sender_addr_code"].notna(), True)
        & np.where(msgs["sender_is_inside"], True, msgs["sender_org_code"].notna())
    )
    reason[reason.isna() & ~sender_ok] = "bad_sender"

    live = set(msgs.loc[reason.isna(), "msg_id"])
    recs = recs[recs["msg_id"].isin(live)]
    bad_rec = recs[~recs["addr_valid"].astype(bool)]
    valid = recs[recs["addr_valid"].astype(bool)].copy()
    has_valid = set(valid["msg_id"])
    reason[reason.isna() & ~msgs["msg_id"].isin(has_valid)] = "no_recipients"

    kept = msgs[reason.isna()].copy()
    excluded = msgs[reason.notna()]
    excluded_reason = reason[reason.notna()]

    valid = valid[valid["msg_id"].isin(set(kept["msg_id"]))]
    valid["tok"] = np.where(
        valid["is_inside"].astype(bool),
        "i" + valid["addr_code"].fillna(""),
        "o" + valid["org_code"].fillna(""),
    )
    counts = valid.pivot_table(
        index="msg_id", columns="kind", values="position", aggfunc="size", fill_value=0
    ).reindex(columns=list(KIND_RANK), fill_value=0)
    valid["rank"] = valid["kind"].map(KIND_RANK)
    valid = valid.sort_values(["msg_id", "rank", "position"], kind="stable")
    inside_dup = valid["is_inside"].astype(bool) & valid.duplicated(["msg_id", "tok"])
    rows = valid[~inside_dup]
    rkey = rows.sort_values(["msg_id", "tok"]).groupby("msg_id")["tok"].agg("|".join)
    n_rec = rows.groupby("msg_id").size()

    kept["sender_tok"] = np.where(
        kept["sender_is_inside"].astype(bool),
        "i" + kept["sender_addr_code"].fillna(""),
        "o" + kept["sender_org_code"].fillna(""),
    )
    kept["rkey"] = kept["msg_id"].map(rkey)
    kept = kept.sort_values("msg_id", kind="stable").reset_index(drop=True)
    kept["gid"] = kept.groupby(["sender_tok", "date_utc", "rkey"], sort=False).ngroup()
    firsts = kept.drop_duplicates("gid").set_index("gid")
    firsts["n_rec"] = firsts["msg_id"].map(n_rec)
    firsts["n_to"] = firsts["msg_id"].map(counts["to"])
    firsts["n_cc"] = firsts["msg_id"].map(counts["cc"])
    firsts["month"] = firsts["date_utc"].dt.strftime("%Y-%m")
    boxes = kept.groupby("gid")["mailbox_code"].agg(frozenset)
    merged_away = kept[kept.duplicated("gid")]

    first_rows = rows[rows["msg_id"].isin(set(firsts["msg_id"]))].copy()
    first_rows["gid"] = first_rows["msg_id"].map(pd.Series(firsts.index, index=firsts["msg_id"]))
    inside_rows = first_rows[first_rows["is_inside"].astype(bool)]
    outside_rows = first_rows[~first_rows["is_inside"].astype(bool)]
    firsts["n_in"] = inside_rows.groupby("gid").size().reindex(firsts.index, fill_value=0)
    firsts["n_out"] = outside_rows.groupby("gid").size().reindex(firsts.index, fill_value=0)

    sender_in = firsts["sender_is_inside"].astype(bool)
    category = pd.Series("internal", index=firsts.index)
    category[sender_in & (firsts["n_out"] > 0)] = "mixed"
    category[sender_in & (firsts["n_in"] == 0)] = "outside_only"
    category[~sender_in & (firsts["n_in"] > 0)] = "emails_in"
    category[~sender_in & (firsts["n_in"] == 0)] = "outside_to_outside"
    firsts["category"] = category

    emails = firsts[sender_in].sort_values("msg_id").copy()
    emails["email_id"] = np.arange(1, len(emails) + 1)
    p99, computed = mass_threshold(emails["n_rec"])
    override = config.MASS_THRESHOLD_OVERRIDE
    threshold = int(override) if override is not None else computed
    emails["is_mass"] = emails["n_rec"] > threshold
    out_emails = pd.DataFrame(
        {
            "email_id": emails["email_id"],
            "date_utc": emails["date_utc"],
            "sender_addr_code": emails["sender_addr_code"],
            "category": emails["category"],
            "n_recipients": emails["n_rec"],
            "is_mass": emails["is_mass"],
        }
    )
    _write(out_emails, "emails", work)

    id_of = emails["email_id"]
    rec_out = inside_rows[inside_rows["gid"].isin(id_of.index)].copy()
    rec_out["email_id"] = rec_out["gid"].map(id_of)
    rec_out = rec_out.sort_values(["email_id", "rank", "position"], kind="stable")
    _write(rec_out[["email_id", "kind", "addr_code"]], "email_recipients", work)

    box_rows = pd.DataFrame(
        [(i, m) for g, i in id_of.items() for m in boxes[g]],
        columns=["email_id", "mailbox_code"],
    )
    box_rows = box_rows.sort_values(["email_id", "mailbox_code"])
    _write(box_rows, "email_mailboxes", work)

    monthly = _monthly(firsts, boxes, outside_rows)
    _write(monthly, "outside_monthly", work)

    pairs, involved = _rule_b(firsts, boxes)
    report = _report(
        msgs, kept, excluded, excluded_reason, bad_rec, merged_away, firsts, emails,
        boxes, pairs, involved, p99, threshold, override,
    )  # fmt: skip
    folder = work / "report"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "clean.json").write_text(json.dumps(report, indent=2) + "\n")
    return report


def _monthly(firsts, boxes, outside_rows) -> pd.DataFrame:
    cols = _arrow_schema("outside_monthly").names
    if firsts.empty:
        return _empty_frame(cols)
    counts = pd.crosstab(firsts["month"], firsts["category"])
    for c in ("outside_only", "mixed", "emails_in", "outside_to_outside"):
        if c not in counts:
            counts[c] = 0
    counted = firsts[firsts["category"].isin(["mixed", "outside_only", "emails_in", "internal"])]
    org_frames = [
        outside_rows.merge(counted[["month"]], left_on="gid", right_index=True, how="inner")[
            ["month", "tok"]
        ]
    ]
    senders = firsts[firsts["category"] == "emails_in"]
    org_frames.append(pd.DataFrame({"month": senders["month"], "tok": senders["sender_tok"]}))
    orgs = pd.concat(org_frames).drop_duplicates().groupby("month").size()
    pairs = [(m, b) for g, m in firsts["month"].items() for b in boxes[g]]
    n_boxes = (
        pd.DataFrame(pairs, columns=["month", "box"]).drop_duplicates().groupby("month").size()
    )
    return pd.DataFrame(
        {
            "month": counts.index,
            "emails_out": counts["outside_only"].to_numpy(),
            "emails_in": counts["emails_in"].to_numpy(),
            "emails_mixed": counts["mixed"].to_numpy(),
            "outside_only": counts["outside_to_outside"].to_numpy(),
            "n_outside_orgs": orgs.reindex(counts.index, fill_value=0).to_numpy(),
            "n_mailboxes": n_boxes.reindex(counts.index, fill_value=0).to_numpy(),
        }
    )


def _quantile(values, q) -> float:
    return round(float(np.percentile(values, q, method="linear")), 2) if len(values) else 0


def _report(
    msgs, kept, excluded, excluded_reason, bad_rec, merged_away, firsts, emails,
    boxes, pairs, involved, p99, threshold, override,
) -> dict:  # fmt: skip
    bad_copies = msgs[msgs["msg_id"].isin(set(bad_rec["msg_id"]))]
    n_rec = emails["n_rec"].to_numpy()

    def people_of(ids):
        return len(set().union(*(boxes[g] for g in ids))) if len(ids) else 0

    def group_cell(mask):
        ids = firsts.index[mask]
        return _cell(len(ids), people_of(ids))

    def cat(name):
        return group_cell((firsts["category"] == name).to_numpy())

    holding = people_of(emails.index)

    def block(block_id, rows, title=None):
        out = {
            "id": block_id,
            "type": "table",
            "columns": ["name", "cell"],
            "rows": [{"name": name, "cell": cell} for name, cell in rows],
        }
        if title:
            out["title"] = title
        return out

    exclusions = [
        (name, _cell((excluded_reason == name).sum(), _people(excluded[excluded_reason == name])))
        for name in sorted(set(excluded_reason))
    ]
    months = [
        (month, _cell(len(sub), people_of(sub.index))) for month, sub in emails.groupby("month")
    ]
    recipients = [
        (f"recipients_{label}", _cell(_quantile(n_rec, q), holding)) for label, q in QUANTILES
    ]
    recipients.append(("recipients_max", _cell(int(n_rec.max()) if len(n_rec) else 0, holding)))
    mass = round(float(emails["is_mass"].mean()), 4) if len(emails) else 0
    zero = round(float((emails["date_utc"].dt.second == 0).mean()), 4) if len(emails) else 0
    return {
        "step": "clean",
        "title": "Noise found",
        "params": {"p99": round(p99, 2), "T": threshold, "override": override},
        "blocks": [
            block(
                "copies",
                [
                    ("copies_read", _cell(len(msgs), _people(msgs))),
                    ("copies_excluded", _cell(len(excluded), _people(excluded))),
                    ("copies_kept", _cell(len(kept), _people(kept))),
                    ("bad_recipients_dropped", _cell(len(bad_rec), _people(bad_copies))),
                    ("copies_merged_away", _cell(len(merged_away), _people(merged_away))),
                    ("emails_after_merge", group_cell(np.ones(len(firsts), dtype=bool))),
                    ("rule_b_candidates", _cell(pairs, len(involved))),
                ],
            ),
            block("exclusions", exclusions),
            block(
                "categories",
                [
                    ("internal", cat("internal")),
                    ("mixed", cat("mixed")),
                    ("outside_only", cat("outside_only")),
                    ("emails_in_file", _cell(len(emails), holding)),
                    (
                        "dropped_outside_sender",
                        group_cell((~firsts["sender_is_inside"]).to_numpy()),
                    ),
                    ("outside_to_inside", cat("emails_in")),
                    ("outside_to_outside", cat("outside_to_outside")),
                ],
            ),
            block(
                "by_month",
                months,
                "Emails kept per month",
            ),
            block("recipients", recipients),
            block(
                "rates",
                [
                    ("mass_share", _cell(mass, holding)),
                    ("share_seconds_zero", _cell(zero, holding)),
                ],
            ),
        ],
    }


def main(argv: list[str] | None = None) -> int:
    started = time.perf_counter()
    try:
        report = run()
        findings, _ = leakscan.scan_paths([config.work_dir()])
    except Exception as exc:
        print(f"clean: failed ({type(exc).__name__})", file=sys.stderr)
        return 1
    if findings:
        print(
            f"clean: leak scan found {len(findings)} problem(s) in the work folder",
            file=sys.stderr,
        )
        return 1
    emails = next(
        r["cell"]["value"]
        for b in report["blocks"]
        for r in b["rows"]
        if r["name"] == "emails_in_file"
    )
    print(f"clean: {emails} emails in {time.perf_counter() - started:.1f} s", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
