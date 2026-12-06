from typing import cast

import pandas as pd

from . import config
from .analyze_measures import TABLE_NAMES
from .risk_attacks import month_index

FIXES = ("none", "day", "month", "suppress", "month+suppress")


KNOWN_FIXES = ("none", "hour", "day", "week", "month", "suppress", "month+suppress")


BAND_WIDTHS = (10, 20, 25, 50)


BAND_MIN_PEOPLE = 10


RELEASE_COLUMNS = (
    "date_utc",
    "sender_person",
    "recipient_person",
    "kind",
    "n_recipients",
    "is_mass",
)


def _floor(series: pd.Series, unit: str) -> pd.Series:
    s = pd.to_datetime(series, utc=True)
    if unit == "hour":
        out = s.dt.floor("h")
    elif unit == "day":
        out = s.dt.floor("D")
    elif unit == "week":
        day = s.dt.floor("D")
        out = day - pd.to_timedelta(day.dt.day_of_week, unit="D")
    else:
        out = s.dt.tz_localize(None).dt.to_period("M").dt.to_timestamp().dt.tz_localize("UTC")
    return out.dt.as_unit("s")


def _rebuild(tables, **changes):
    fields = {name: getattr(tables, name) for name in TABLE_NAMES}
    fields.update(changes)
    return type(tables)(**fields)


def _rare_person_months(tables) -> pd.MultiIndex:
    sent = tables.emails.loc[:, ["email_id", "date_utc"]].merge(tables.email_senders, on="email_id")
    net = tables.network
    parts = [
        pd.DataFrame({"p": sent["sender_person"], "m": month_index(sent["date_utc"])}),
        pd.DataFrame({"p": net["recipient_person"], "m": month_index(net["date_utc"])}),
    ]
    counts = pd.concat(parts, ignore_index=True).groupby(["p", "m"]).size()
    return cast(pd.MultiIndex, counts.loc[counts < config.MIN_EMAILS_MONTH].index)


def _suppress(tables):
    rare = _rare_person_months(tables)
    net = tables.network
    m = month_index(net["date_utc"])
    drop = pd.MultiIndex.from_arrays([net["sender_person"], m]).isin(rare) | (
        pd.MultiIndex.from_arrays([net["recipient_person"], m]).isin(rare)
    )
    sent = tables.emails[["email_id", "date_utc"]].merge(tables.email_senders, on="email_id")
    gone = pd.MultiIndex.from_arrays([sent["sender_person"], month_index(sent["date_utc"])]).isin(
        rare
    )
    dropped = set(sent.loc[gone, "email_id"])

    def keep(df):
        return df[~df["email_id"].isin(dropped)].reset_index(drop=True)

    return _rebuild(
        tables,
        network=net[~drop].reset_index(drop=True),
        emails=keep(tables.emails),
        email_senders=keep(tables.email_senders),
        email_mailboxes=keep(tables.email_mailboxes),
    )


def apply_fix(tables, fix: str):
    if fix not in KNOWN_FIXES:
        raise ValueError(f"unknown fix: {fix}")
    if fix == "none":
        return tables
    if fix in ("suppress", "month+suppress"):
        tables = _suppress(tables)
    unit = {"month+suppress": "month", "suppress": None}.get(fix, fix)
    if unit is None:
        return tables
    net = tables.network.assign(date_utc=_floor(tables.network["date_utc"], unit))
    emails = tables.emails.assign(date_utc=_floor(tables.emails["date_utc"], unit))
    return _rebuild(tables, network=net, emails=emails)


def release(tables) -> pd.DataFrame:
    cols = list(RELEASE_COLUMNS)
    rel = tables.network[cols]
    return rel.sort_values(
        ["date_utc", "sender_person", "recipient_person", "kind", "n_recipients"],
        kind="stable",
        ignore_index=True,
    )


def labels_from_key(persons: pd.DataFrame, codes) -> dict[str, str]:
    df = persons
    if "join_rule" in df.columns:
        base = df.loc[df["join_rule"].isin(["base", "single"])]
        df = pd.concat([base, df.loc[~df["person_code"].isin(base["person_code"])]])
    best = cast(pd.Series, df.groupby("person_code")["addr_code"].min())
    return {c: str(best.get(c, c)) for c in codes}


def band_width(n: int) -> int:
    for w in BAND_WIDTHS:
        if n * w >= 100 * BAND_MIN_PEOPLE:
            return w
    return 100


def band_label(reid: int, n: int) -> str:
    if n <= 0:
        return "n/a"
    w = band_width(n)
    idx = min(reid * 100 // (n * w), 100 // w - 1)
    return f"{idx * w}-{(idx + 1) * w}%"


def all_band_labels() -> frozenset[str]:
    return frozenset(
        f"{i * w}-{(i + 1) * w}%" for w in (*BAND_WIDTHS, 100) for i in range(100 // w)
    )
