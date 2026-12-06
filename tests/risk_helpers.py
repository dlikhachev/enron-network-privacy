import hashlib
import json
import random
from typing import cast

import pandas as pd

from enron_net import analyze
from enron_net.analyze import WorkTables
from enron_net.analyze_sent import MEASURES, PERIODS, Comparison


def code(name: str, salt: str = "") -> str:
    return hashlib.sha256((salt + name).encode()).hexdigest()[:16]


def ts(text: str) -> pd.Timestamp:
    return cast(pd.Timestamp, pd.Timestamp(text, tz="UTC")).as_unit("s")


def build(mails, owners=(), salt=""):
    """mails: (email_id, 'YYYY-MM-DD HH:MM:SS', sender, [recipients]) with plain names."""
    net, emails, senders, boxes = [], [], [], []
    for eid, when, sender, recips in mails:
        t = ts(when)
        emails.append((eid, t, code(sender, salt) + "x", "internal", len(recips), False))
        senders.append((eid, code(sender, salt)))
        boxes.append((eid, code("box-" + sender, salt)))
        for r in recips:
            net.append((eid, t, code(sender, salt), code(r, salt), "to", len(recips), False))
    cols = ["email_id", "date_utc", "sender_person", "recipient_person", "kind"]
    network = pd.DataFrame(net, columns=cols + ["n_recipients", "is_mass"])
    emails = pd.DataFrame(
        emails,
        columns=["email_id", "date_utc", "sender_addr_code", "category", "n_recipients", "is_mass"],
    )
    own = pd.DataFrame(
        [(code("box-" + o, salt), code(o, salt)) for o in owners],
        columns=["mailbox_code", "owner_person"],
    )
    for df in (network, emails):
        df["date_utc"] = pd.to_datetime(df["date_utc"], utc=True).dt.as_unit("s")
    return WorkTables(
        network,
        emails,
        pd.DataFrame(boxes, columns=["email_id", "mailbox_code"]),
        own,
        pd.DataFrame(senders, columns=["email_id", "sender_person"]),
    )


def persons_for(names, salt=""):
    return pd.DataFrame(
        [(code(n, salt) + "", code(n, salt), "single", 1) for n in names],
        columns=["addr_code", "person_code", "join_rule", "group_size"],
    )


VALUES = {"up": (2.0, 1.0, 3.0), "down": (-2.0, -3.0, -1.0), "none": (0.0, -1.0, 1.0)}


def comparisons(dec_sent="up", **overrides):
    out = []
    for measure, _, _ in MEASURES:
        for period, _, _ in PERIODS[1:]:
            v = overrides.get(
                f"{measure}_{period}", dec_sent if (measure, period) == ("sent", "dec") else "none"
            )
            value, lo, hi = VALUES[v]
            out.append(Comparison(measure, period, value, lo, hi, 30))
    return out


def analyze_json(start="2000-11", end="2001-12", dec_sent="up", **overrides):
    table = analyze._evidence_table(comparisons(dec_sent, **overrides))
    return {
        "step": "analyze",
        "params": {"period_start": start, "period_end": end},
        "blocks": [table],
    }


def generate(seed=7, n_people=70, salt="", pre=3, post=9):
    rng = random.Random(seed)
    names = [f"p{i}" for i in range(n_people)]
    months = [(2000, m) for m in (11, 12)] + [(2001, m) for m in range(1, 13)]
    mails, eid = [], 0
    for y, m in months:
        volume = pre if (y, m) < (2001, 3) else post
        for s in names:
            for _ in range(rng.randint(volume, volume + 4)):
                eid += 1
                day, sec = rng.randint(1, 28), rng.randint(0, 86399)
                when = (
                    f"{y}-{m:02d}-{day:02d} {sec // 3600:02d}:{sec // 60 % 60:02d}:{sec % 60:02d}"
                )
                recips = rng.sample([n for n in names if n != s], rng.randint(1, 3))
                mails.append((eid, when, s, recips))
    return names, mails


def stub_compare(tables, boot=None, seed=None):
    per = tables.emails["date_utc"].dt.tz_localize(None).dt.strftime("%Y-%m").value_counts()
    rose = per.get("2001-12", 0) > 1.5 * per.get("2001-02", 0)
    return comparisons("up" if rose else "none")


def block_by_id(result, block_id):
    return next(b for b in result["blocks"] if b["id"] == block_id)


def check_block(result):
    return block_by_id(result, "finding_check")


def dump(result) -> str:
    return json.dumps(result, sort_keys=True)
