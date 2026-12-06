from typing import NamedTuple

import numpy as np

from . import config
from .analyze_measures import OUTSIDE_CATEGORIES, WorkTables, held_mail, month_range

MONTHS = month_range("2001-01", "2001-12")
PERIODS = (
    ("base", "Jan–Mar 2001", MONTHS[0:3]),
    ("apr_jun", "Apr–Jun 2001", MONTHS[3:6]),
    ("jul_sep", "Jul–Sep 2001", MONTHS[6:9]),
    ("oct_nov", "Oct–Nov 2001", MONTHS[9:11]),
    ("dec", "Dec 2001", MONTHS[11:]),
)
PERIOD_LABEL = {key: label for key, label, _ in PERIODS}
MEASURES = (
    ("sent", "Emails sent", "log"),
    ("per_email", "Colleagues per sent email", "raw"),
    ("outside", "Sent mail going outside Enron", "pts"),
    ("top3", "Sent mail to the three most-written colleagues", "pts"),
)
UNIT = {"log": "% change", "raw": "colleagues", "pts": "points"}
MEASURE_LABEL = {key: label for key, label, _ in MEASURES}
KIND = {key: kind for key, _, kind in MEASURES}
DECIMALS = {"log": 1, "pts": 1, "raw": 2}
LEVEL = 95
N_COMPARISONS = len(MEASURES) * (len(PERIODS) - 1)
EARLY = ("apr_jun", "jul_sep")
VOLUME = "sent"
TOP_N = 3


class Comparison(NamedTuple):
    measure: str
    period: str
    value: float | None
    lo: float | None
    hi: float | None
    n: int


class SentCounts(NamedTuple):
    arrays: dict[str, np.ndarray]
    elig: np.ndarray


def _grid(shape, rows, cols, values=1) -> np.ndarray:
    out = np.zeros(shape)
    np.add.at(out, (rows, cols), values)
    return out


def sent_counts(tables: WorkTables) -> SentCounts:
    held = held_mail(tables, MONTHS)
    people = sorted(tables.owners["owner_person"].unique())
    own_idx = {p: i for i, p in enumerate(people)}
    mon_idx = {m: i for i, m in enumerate(MONTHS)}
    shape = (len(people), len(MONTHS))
    sent = held.loc[held["sent"]].assign(
        o=lambda d: d["owner_person"].map(own_idx).astype(int),
        m=lambda d: d["month"].map(mon_idx).astype(int),
    )
    all_sent = _grid(shape, sent["o"].to_numpy(), sent["m"].to_numpy())
    elig = all_sent >= config.MIN_SENT
    in_scope = elig[sent["o"].to_numpy(), sent["m"].to_numpy()] & ~sent["is_mass"].astype(bool)
    kept = sent.loc[in_scope]
    pairs = tables.network.loc[
        tables.network["sender_person"] != tables.network["recipient_person"],
        ["email_id", "recipient_person"],
    ].drop_duplicates()
    n_links = pairs.groupby("email_id").size()
    kept = kept.assign(n_links=kept["email_id"].map(n_links).fillna(0).astype(int))
    o, m = kept["o"].to_numpy(), kept["m"].to_numpy()
    linked = kept["n_links"].to_numpy() > 0
    best = (
        kept.loc[:, ["email_id", "o", "m"]]
        .merge(pairs, on="email_id")
        .groupby(["o", "m", "recipient_person"])
        .size()
        .rename("c")
        .reset_index()
        .sort_values("c", ascending=False)
        .groupby(["o", "m"])
        .head(TOP_N)
        .groupby(["o", "m"])["c"]
        .sum()
    )
    top3 = np.zeros(shape)
    if len(best):
        top3[
            best.index.get_level_values(0).to_numpy(), best.index.get_level_values(1).to_numpy()
        ] = best.to_numpy()
    arrays = {
        "all_sent": all_sent,
        "sent": _grid(shape, o, m),
        "outside": _grid(shape, o, m, kept["category"].isin(OUTSIDE_CATEGORIES).to_numpy()),
        "sent_linked": _grid(shape, o[linked], m[linked]),
        "links": _grid(shape, o[linked], m[linked], kept["n_links"].to_numpy()[linked]),
        "top3": top3,
    }
    members = np.flatnonzero(elig.any(axis=1))
    keys = np.concatenate([arrays[k][members] for k in arrays], axis=1).astype(np.int64)
    order = members[np.lexsort(keys.T[::-1])] if len(members) else members
    return SentCounts({k: v[order] for k, v in arrays.items()}, elig[order])


def _mean(values: np.ndarray, mask: np.ndarray) -> np.ndarray:
    count = mask.sum(axis=1)
    total = np.where(mask, values, 0.0).sum(axis=1)
    return np.where(count > 0, total / np.maximum(count, 1), np.nan)


def _ratio(num: np.ndarray, den: np.ndarray) -> np.ndarray:
    return np.where(den > 0, num / np.maximum(den, 1), np.nan)


def present(c: SentCounts, months: list[str]) -> np.ndarray:
    idx = [MONTHS.index(m) for m in months]
    return c.elig[:, idx].sum(axis=1) >= (len(idx) + 1) // 2


def period_values(c: SentCounts, months: list[str]) -> dict[str, np.ndarray]:
    idx = [MONTHS.index(m) for m in months]
    a = {k: v[:, idx] for k, v in c.arrays.items()}
    mask = c.elig[:, idx]

    def total(name):
        return np.where(mask, a[name], 0.0).sum(axis=1)

    share = np.where(a["links"] > 0, a["top3"] / np.maximum(a["links"], 1), np.nan)
    return {
        "sent": _mean(np.log1p(a["sent"]), mask),
        "per_email": _ratio(total("links"), total("sent_linked")),
        "outside": _ratio(total("outside"), total("sent")),
        "top3": _mean(share, mask & (a["links"] > 0)),
    }


def _scale(x, kind: str):
    if kind == "log":
        return (np.exp(x) - 1) * 100
    return x * 100 if kind == "pts" else x


def _compare(d: np.ndarray, kind: str, boot: int, seed: int):
    n = len(d)
    if n < config.MIN_PEOPLE:
        return None, None, None
    draws = np.random.default_rng(seed).integers(0, n, size=(boot, n))
    lo, hi = np.quantile(_scale(d[draws].mean(axis=1), kind), [0.025, 0.975])
    digits = DECIMALS[kind]
    return tuple(round(float(x), digits) for x in (_scale(d.mean(), kind), lo, hi))


def compare_periods(
    tables: WorkTables, boot: int | None = None, seed: int | None = None
) -> list[Comparison]:
    boot = config.BOOTSTRAP_B if boot is None else boot
    seed = config.SEED if seed is None else seed
    c = sent_counts(tables)
    values = {key: period_values(c, months) for key, _, months in PERIODS}
    there = {key: present(c, months) for key, _, months in PERIODS}
    diffs = {
        (key, measure): values[key][measure] - values["base"][measure]
        for key, _, _ in PERIODS[1:]
        for measure, _, _ in MEASURES
    }
    keep = {
        key: there["base"]
        & there[key]
        & ~np.any([np.isnan(diffs[(key, m)]) for m, _, _ in MEASURES], axis=0)
        for key, _, _ in PERIODS[1:]
    }
    out = []
    for measure, _, kind in MEASURES:
        for key, _, _ in PERIODS[1:]:
            value, lo, hi = _compare(diffs[(key, measure)][keep[key]], kind, boot, seed)
            out.append(Comparison(measure, key, value, lo, hi, int(keep[key].sum())))
    return out


def owners_present(tables: WorkTables) -> dict[str, int]:
    c = sent_counts(tables)
    return {key: int(present(c, months).sum()) for key, _, months in PERIODS}


def verdict(c: Comparison) -> str:
    if c.value is None or c.lo is None or c.hi is None:
        return "hidden"
    if c.lo > 0:
        return "up"
    return "down" if c.hi < 0 else "none"
