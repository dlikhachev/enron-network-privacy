import math
from dataclasses import dataclass
from pathlib import Path
from typing import cast

import numpy as np
import pandas as pd

from . import config

TABLE_NAMES = ("network", "emails", "email_mailboxes", "owners", "email_senders")


OUTSIDE_CATEGORIES = ("mixed", "outside_only")


@dataclass(frozen=True)
class WorkTables:
    network: pd.DataFrame
    emails: pd.DataFrame
    email_mailboxes: pd.DataFrame
    owners: pd.DataFrame
    email_senders: pd.DataFrame


@dataclass(frozen=True)
class Period:
    start: str
    end: str


def month_range(start: str, end: str) -> list[str]:
    y, m = int(start[:4]), int(start[5:])
    out = []
    while f"{y}-{m:02d}" <= end:
        out.append(f"{y}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def load_tables(work: Path) -> WorkTables:
    return WorkTables(*(pd.read_parquet(work / f"{name}.parquet") for name in TABLE_NAMES))


def held_mail(tables: WorkTables, months: list[str] | None) -> pd.DataFrame:
    emails = tables.emails.loc[:, ["email_id", "date_utc", "category", "is_mass"]].copy()
    emails["month"] = emails["date_utc"].dt.strftime("%Y-%m")
    if months is not None:
        emails = emails.loc[emails["month"].isin(months)]
    held = (
        tables.email_mailboxes.merge(tables.owners, on="mailbox_code")[["email_id", "owner_person"]]
        .drop_duplicates()
        .merge(emails.loc[:, ["email_id", "month", "category", "is_mass"]], on="email_id")
        .merge(tables.email_senders, on="email_id", how="left")
    )
    held["sent"] = held["sender_person"] == held["owner_person"]
    return held


def coverage(tables: WorkTables) -> tuple[list[str], list[int]]:
    held = held_mail(tables, None)
    if held.empty:
        return [], []
    months = month_range(cast(str, held["month"].min()), cast(str, held["month"].max()))
    sent = held.loc[held["sent"]].groupby(["owner_person", "month"]).size()
    ok = sent.loc[sent >= config.MIN_SENT].reset_index().groupby("month").size()
    return months, [int(ok.get(m, 0)) for m in months]


def find_period(tables: WorkTables) -> Period | None:
    months, counts = coverage(tables)
    peak = max(counts, default=0)
    if peak == 0:
        return None
    keep = [m for m, c in zip(months, counts, strict=True) if 2 * c >= peak]
    return Period(keep[0], keep[-1])


def cell(value, n_people):
    if isinstance(value, float | np.floating):
        value = None if math.isnan(value) else round(float(value), 2)
    elif value is not None:
        value = int(value)
    return {"value": value, "n_people": int(n_people)}
