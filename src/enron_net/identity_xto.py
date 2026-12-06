from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, cast

import pandas as pd

from .identity_core import AddrInfo, Resolution, person_keys
from .identity_names import name_key, split_names

MIN_EMAILS = 10
MIN_GAIN_PER_ACTIVE = (1, 20)
MAX_CONFLICT = (1, 100)
FIELDS = (("x_to", "to"), ("x_cc", "cc"))


@dataclass
class XTest:
    active: set[str]
    extra: int
    pairings: int
    checkable: int
    conflicts: int
    verdict: str

    @property
    def gain_ratio(self) -> float:
        return self.extra / len(self.active) if self.active else 0.0

    @property
    def conflict_ratio(self) -> float:
        return self.conflicts / self.checkable if self.checkable else 0.0


def pairings(xnames: pd.DataFrame, recipients: pd.DataFrame) -> list[tuple[str, str, str]]:
    out: list[tuple[str, str, str]] = []
    for field, kind in FIELDS:
        x = xnames.loc[xnames["field"] == field]
        if x.empty:
            continue
        rec = recipients.loc[recipients["kind"] == kind].sort_values(["msg_id", "position"])
        by_msg: dict[int, list[tuple[object, bool]]] = defaultdict(list)
        for row in cast(Iterable[Any], rec.itertuples(index=False)):
            by_msg[row.msg_id].append((row.addr_code, bool(row.is_inside)))
        for row in cast(Iterable[Any], x.sort_values("msg_id").itertuples(index=False)):
            names = split_names(row.raw_value or "")
            recs = by_msg.get(row.msg_id, [])
            if not names or len(names) != len(recs):
                continue
            for name, (addr, inside) in zip(names, recs, strict=True):
                if inside and isinstance(addr, str):
                    out.append((addr, field, name))
    return out


def extra_names(pairs: list[tuple[str, str, str]]) -> dict[str, list[str]]:
    counts: dict[tuple[str, str], Counter[str]] = defaultdict(Counter)
    for addr, field, name in pairs:
        counts[(addr, field)][name] += 1
    out: dict[str, list[str]] = defaultdict(list)
    for (addr, _field), c in sorted(counts.items()):
        out[addr].append(min(c, key=lambda n: (-c[n], n)))
    return dict(out)


def evaluate(
    infos: dict[str, AddrInfo],
    without: Resolution,
    with_: Resolution,
    pairs: list[tuple[str, str, str]],
    email_counts: dict[str, int],
) -> XTest:
    active = {a for a, n in email_counts.items() if n >= MIN_EMAILS and a in infos}

    def joined(res: Resolution) -> set[str]:
        return {a for g in res.groups if len(g) >= 2 for a in g if a in active}

    extra = len(joined(with_)) - len(joined(without))
    holders: dict[str, list[frozenset[str]]] = defaultdict(list)
    for g in without.groups:
        for key in person_keys(infos, g):
            holders[key].append(frozenset(g))
    distinct = {
        (addr, (key.key if (key := name_key(name)) else name.lower())) for addr, _f, name in pairs
    }
    checkable = conflicts = 0
    for addr, key in distinct:
        if key not in holders:
            continue
        checkable += 1
        if not any(addr in g for g in holders[key]):
            conflicts += 1
    keep = (
        len(active) > 0
        and extra * MIN_GAIN_PER_ACTIVE[1] >= len(active) * MIN_GAIN_PER_ACTIVE[0]
        and conflicts * MAX_CONFLICT[1] <= checkable * MAX_CONFLICT[0]
    )
    return XTest(active, extra, len(distinct), checkable, conflicts, "keep" if keep else "drop")
