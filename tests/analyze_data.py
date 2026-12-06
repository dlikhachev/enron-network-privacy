from typing import cast

import numpy as np
import pandas as pd

from enron_net import schema
from enron_net.analyze import WorkTables

WORK_TABLES = ("network", "emails", "email_mailboxes", "owners", "email_senders")


def hexcode(n: int) -> str:
    return format(n, "016x")


def _ts(values) -> pd.Series:
    return pd.to_datetime(pd.Series(values), utc=True).astype("datetime64[s, UTC]")


def _frame(name: str, data: pd.DataFrame) -> pd.DataFrame:
    df = data
    expected = list(schema.BY_NAME[f"{name}.parquet"].column_names)
    assert set(df.columns) == set(expected), name
    return df


def tables_from_spec(emails: list[dict], owners: dict[str, str]) -> WorkTables:
    """emails: id, date, sender, to, boxes, category, mass; owners: mailbox -> person."""
    em, mb, sn, net = [], [], [], []
    for e in emails:
        category = e.get("category", "internal")
        mass = e.get("mass", False)
        em.append((e["id"], e["date"], hexcode(1), category, len(e["to"]), mass))
        mb += [(e["id"], b) for b in e["boxes"]]
        sn.append((e["id"], e["sender"]))
        net += [(e["id"], e["date"], e["sender"], r, "to", len(e["to"]), mass) for r in e["to"]]
    cols = ["email_id", "date_utc", "sender_addr_code", "category", "n_recipients", "is_mass"]
    emails_df = pd.DataFrame(em, columns=cols)
    emails_df["date_utc"] = _ts(emails_df["date_utc"])
    ncols = ["email_id", "date_utc", "sender_person", "recipient_person", "kind"]
    ncols += ["n_recipients", "is_mass"]
    network = pd.DataFrame(net, columns=ncols)
    network["date_utc"] = _ts(network["date_utc"])
    return WorkTables(
        _frame("network", network),
        _frame("emails", emails_df),
        _frame("email_mailboxes", pd.DataFrame(mb, columns=["email_id", "mailbox_code"])),
        _frame(
            "owners",
            pd.DataFrame(sorted(owners.items()), columns=["mailbox_code", "owner_person"]),
        ),
        _frame("email_senders", pd.DataFrame(sn, columns=["email_id", "sender_person"])),
    )


def make_tables(
    months: list[str],
    n_owners: int = 20,
    seed: int = 0,
    sent: tuple[int, int] = (12, 16),
    pool: int = 6,
    outside_p: float = 0.1,
    change_month: str | None = None,
    sent_after: tuple[int, int] | None = None,
    outside_after: float | None = None,
):
    emails, mbox, owners, senders, net = [], [], [], [], []
    next_id = 0
    for i in range(n_owners):
        rng = np.random.default_rng([seed, i])
        person, box = hexcode(0x1000 + i), hexcode(0x2000 + i)
        owners.append((box, person))
        for month in months:
            changed = change_month is not None and month >= change_month
            lo, hi = sent_after if changed and sent_after else sent
            share = outside_after if changed and outside_after is not None else outside_p
            n = int(rng.integers(lo, hi + 1))
            picks = rng.integers(0, pool, size=(n, 2))
            days = rng.integers(1, 29, size=n)
            mixed = rng.random(n) < share
            for e in range(n):
                next_id += 1
                ts = pd.Timestamp(f"{month}-{days[e]:02d} 12:00:00", tz="UTC")
                emails.append(
                    (next_id, ts, hexcode(1), "mixed" if mixed[e] else "internal", 2, False)
                )
                mbox.append((next_id, box))
                senders.append((next_id, person))
                for r in sorted(set(picks[e].tolist())):
                    contact = hexcode((1 << 32) + i * 1000 + r)
                    net.append((next_id, ts, person, contact, "to", 2, False))
    cols = ["email_id", "date_utc", "sender_addr_code", "category", "n_recipients", "is_mass"]
    emails_df = pd.DataFrame(emails, columns=cols)
    ncols = ["email_id", "date_utc", "sender_person", "recipient_person", "kind"]
    ncols += ["n_recipients", "is_mass"]
    emails_df["date_utc"] = emails_df["date_utc"].astype("datetime64[s, UTC]")
    network = pd.DataFrame(net, columns=ncols)
    network["date_utc"] = network["date_utc"].astype("datetime64[s, UTC]")
    return WorkTables(
        _frame("network", network),
        _frame("emails", emails_df),
        _frame("email_mailboxes", pd.DataFrame(mbox, columns=["email_id", "mailbox_code"])),
        _frame("owners", pd.DataFrame(owners, columns=["mailbox_code", "owner_person"])),
        _frame("email_senders", pd.DataFrame(senders, columns=["email_id", "sender_person"])),
    )


def recode(tables: WorkTables, rng: np.random.Generator) -> WorkTables:
    people = pd.concat(
        [
            tables.network["sender_person"],
            tables.network["recipient_person"],
            tables.owners["owner_person"],
            tables.email_senders["sender_person"],
        ]
    ).unique()
    boxes = tables.owners["mailbox_code"].unique()
    pmap = dict(
        zip(people, [hexcode(int(x)) for x in rng.permutation(len(people)) + 77], strict=True)
    )
    bmap = dict(
        zip(boxes, [hexcode(int(x)) for x in rng.permutation(len(boxes)) + 5000], strict=True)
    )
    net = tables.network.assign(
        sender_person=tables.network["sender_person"].map(pmap.get),
        recipient_person=tables.network["recipient_person"].map(pmap.get),
    )
    owners = tables.owners.assign(
        mailbox_code=tables.owners["mailbox_code"].map(bmap.get),
        owner_person=tables.owners["owner_person"].map(pmap.get),
    )
    mb = tables.email_mailboxes.assign(
        mailbox_code=tables.email_mailboxes["mailbox_code"].map(bmap.get)
    )
    sn = tables.email_senders.assign(
        sender_person=tables.email_senders["sender_person"].map(pmap.get)
    )
    shuffled = [
        df.sample(frac=1, random_state=int(rng.integers(1 << 30))).reset_index(drop=True)
        for df in (net, tables.emails, mb, owners, sn)
    ]
    return WorkTables(*shuffled)


def write_work(tables: WorkTables, work) -> None:
    work.mkdir(parents=True, exist_ok=True)
    for name in WORK_TABLES:
        getattr(tables, name).to_parquet(work / f"{name}.parquet", index=False)


def clone_owner(tables: WorkTables, person: str, new_person: str) -> WorkTables:
    owners = tables.owners[tables.owners["owner_person"] == person]
    box = cast(pd.Series, owners["mailbox_code"]).iloc[0]
    new_box = hexcode(0x9000)
    ids = tables.email_mailboxes.loc[tables.email_mailboxes["mailbox_code"] == box, "email_id"]
    offset = int(cast(pd.Series, tables.emails["email_id"]).max())
    pick = lambda df: df[df["email_id"].isin(ids)].assign(email_id=lambda d: d["email_id"] + offset)  # noqa: E731
    net = pick(tables.network).assign(sender_person=new_person)
    return WorkTables(
        pd.concat([tables.network, net], ignore_index=True),
        pd.concat([tables.emails, pick(tables.emails)], ignore_index=True),
        pd.concat(
            [tables.email_mailboxes, pick(tables.email_mailboxes).assign(mailbox_code=new_box)],
            ignore_index=True,
        ),
        pd.concat(
            [
                tables.owners,
                pd.DataFrame({"mailbox_code": [new_box], "owner_person": [new_person]}),
            ],
            ignore_index=True,
        ),
        pd.concat(
            [tables.email_senders, pick(tables.email_senders).assign(sender_person=new_person)],
            ignore_index=True,
        ),
    )


def swap_people(tables: WorkTables, a: str, b: str) -> WorkTables:
    def swap(col):
        return col.map({a: b, b: a}).fillna(col)

    return WorkTables(
        tables.network.assign(
            sender_person=swap(tables.network["sender_person"]),
            recipient_person=swap(tables.network["recipient_person"]),
        ),
        tables.emails,
        tables.email_mailboxes,
        tables.owners.assign(owner_person=swap(tables.owners["owner_person"])),
        tables.email_senders.assign(sender_person=swap(tables.email_senders["sender_person"])),
    )
