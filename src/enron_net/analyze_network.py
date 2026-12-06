from typing import NamedTuple

import numpy as np

from .analyze_measures import OUTSIDE_CATEGORIES, WorkTables
from .analyze_sent import MONTHS, PERIODS


class MonthlyNetwork(NamedTuple):
    month: str
    people: int
    links: int
    emails: int
    colleagues: float
    outside_share: float
    senders: int


class Retention(NamedTuple):
    period: str
    owners: int
    emails: int
    share: float


def monthly_networks(tables: WorkTables) -> list[MonthlyNetwork]:
    net = tables.network.loc[~tables.network["is_mass"].astype(bool)]
    net = net.loc[net["sender_person"] != net["recipient_person"]]
    net = net.assign(month=net["date_utc"].dt.strftime("%Y-%m"))
    em = tables.emails.loc[~tables.emails["is_mass"].astype(bool)]
    em = em.assign(month=em["date_utc"].dt.strftime("%Y-%m"))
    out = []
    for month in MONTHS:
        n = net.loc[net["month"] == month]
        e = em.loc[em["month"] == month]
        people = len(set(n["sender_person"]) | set(n["recipient_person"]))
        ends = np.sort(n[["sender_person", "recipient_person"]].to_numpy().astype(str), axis=1)
        links = len(set(map(tuple, ends.tolist())))
        outside = int(e["category"].isin(OUTSIDE_CATEGORIES).sum())
        out.append(
            MonthlyNetwork(
                month,
                people,
                links,
                int(n["email_id"].nunique()),
                round(2 * links / people, 2) if people else 0.0,
                round(100 * outside / len(e), 1) if len(e) else 0.0,
                int(e["sender_addr_code"].nunique()),
            )
        )
    return out


def retention(tables: WorkTables) -> list[Retention]:
    em = tables.emails.loc[~tables.emails["is_mass"].astype(bool), ["email_id", "date_utc"]]
    em = em.assign(month=em["date_utc"].dt.strftime("%Y-%m"))
    em = em.loc[em["month"].isin(MONTHS)]
    owners = list(tables.owners["owner_person"].unique())
    sent = tables.email_senders.loc[tables.email_senders["sender_person"].isin(owners)].merge(
        em[["email_id", "month"]], on="email_id"
    )
    boxes = (
        tables.email_mailboxes.merge(tables.owners, on="mailbox_code")[["email_id", "owner_person"]]
        .drop_duplicates()
        .merge(sent, on="email_id")
    )
    own = set(boxes.loc[boxes["owner_person"] == boxes["sender_person"], "email_id"])
    other = boxes.loc[boxes["owner_person"] != boxes["sender_person"]].drop_duplicates("email_id")
    other = other.assign(in_own=other["email_id"].isin(own))
    out = []
    for _, label, months in PERIODS:
        part = other.loc[other["month"].isin(months)]
        share = round(100 * float(part["in_own"].mean()), 1) if len(part) else 0.0
        out.append(Retention(label, int(part["sender_person"].nunique()), len(part), share))
    return out
