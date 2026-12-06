import hashlib
from typing import NamedTuple

import numpy as np
import pandas as pd

from .analyze_measures import Period

MAX_ROUNDS = 10


def month_index(series: pd.Series) -> pd.Series:
    s = pd.to_datetime(series, utc=True)
    return (s.dt.year * 12 + s.dt.month - 1).astype("int64")


def seconds(series: pd.Series) -> pd.Series:
    return pd.to_datetime(series, utc=True).dt.as_unit("s").astype("int64")


class Side:
    """Integer-coded release rows for one side (the real codes or the attacker's labels)."""

    def __init__(self, net: pd.DataFrame, rename: dict[str, str] | None = None):
        sender = pd.Series(net["sender_person"])
        recipient = pd.Series(net["recipient_person"])
        if rename is not None:
            sender = sender.map(lambda c: rename.get(c, c))
            recipient = recipient.map(lambda c: rename.get(c, c))
        both: pd.Series = pd.concat([sender, recipient], ignore_index=True)
        names = pd.Index(pd.unique(both)).sort_values()
        self.names = list(names)
        self.index = {n: i for i, n in enumerate(self.names)}
        self.s = names.get_indexer(sender).astype("int64")
        self.r = names.get_indexer(recipient).astype("int64")
        self.t = seconds(pd.Series(net["date_utc"])).to_numpy()
        self.n = net["n_recipients"].to_numpy().astype("int64")
        self.month = month_index(pd.Series(net["date_utc"])).to_numpy()

    @property
    def size(self) -> int:
        return len(self.names)


def _slices(node_sorted: np.ndarray, n_nodes: int) -> np.ndarray:
    return np.searchsorted(node_sorted, np.arange(n_nodes + 1))


def _digest(*parts: bytes) -> bytes:
    h = hashlib.sha256()
    for p in parts:
        h.update(len(p).to_bytes(8, "little"))
        h.update(p)
    return h.digest()


def _pairs(nodes: np.ndarray, vals: np.ndarray, n_nodes: int) -> list[bytes]:
    df = pd.DataFrame({"u": nodes, "v": vals}).drop_duplicates().sort_values(["u", "v"])
    u, v = df["u"].to_numpy(), df["v"].to_numpy().astype("int64")
    cut = _slices(u, n_nodes)
    return [v[cut[i] : cut[i + 1]].tobytes() for i in range(n_nodes)]


def exact_time(side: Side, key_scale: int) -> list[bytes]:
    key = side.t * key_scale + side.n
    sent = _pairs(side.s, key, side.size)
    got = _pairs(side.r, key, side.size)
    return [_digest(a, b) for a, b in zip(sent, got, strict=True)]


def _in_period(side: Side, lo: int, hi: int) -> np.ndarray:
    return (side.month >= lo) & (side.month <= hi)


def monthly_vectors(side: Side, lo: int, hi: int) -> list[bytes]:
    keep = _in_period(side, lo, hi)
    s, r, m = side.s[keep], side.r[keep], side.month[keep]
    sent = pd.DataFrame({"u": s, "m": m}).groupby(["u", "m"]).size().to_frame("sent")
    got = pd.DataFrame({"u": r, "m": m}).groupby(["u", "m"]).size().to_frame("got")
    links = pd.concat(
        [pd.DataFrame({"u": s, "m": m, "v": r}), pd.DataFrame({"u": r, "m": m, "v": s})]
    ).drop_duplicates()
    contacts = links.groupby(["u", "m"]).size().to_frame("contacts")
    table = pd.concat([sent, got, contacts], axis=1).fillna(0).astype("int64").reset_index()
    table = table.sort_values(["u", "m"])
    cut = _slices(table["u"].to_numpy(), side.size)
    values = table[["m", "sent", "got", "contacts"]].to_numpy().astype("int64")
    return [values[cut[i] : cut[i + 1]].tobytes() for i in range(side.size)]


def _edges(side: Side, lo: int, hi: int, offset: int) -> pd.DataFrame:
    keep = _in_period(side, lo, hi)
    links = (
        pd.DataFrame({"a": side.s[keep], "b": side.r[keep], "m": side.month[keep]})
        .groupby(["a", "b", "m"])
        .size()
        .to_frame("cnt")
        .reset_index()
    )
    out = links.rename(columns={"a": "u", "b": "v"}).assign(d=0)
    inc = links.rename(columns={"b": "u", "a": "v"}).assign(d=1)
    both = pd.concat([out, inc], ignore_index=True)
    both["u"] += offset
    both["v"] += offset
    return both


def refine(real: Side, other: Side, lo: int, hi: int) -> tuple[list[bytes], list[bytes], int, bool]:
    init_r = monthly_vectors(real, lo, hi)
    init_o = monthly_vectors(other, lo, hi)
    colours = np.empty(real.size + other.size, dtype=object)
    colours[: real.size] = init_r
    colours[real.size :] = init_o
    edges = pd.concat(
        [_edges(real, lo, hi, 0), _edges(other, lo, hi, real.size)], ignore_index=True
    )
    total = len(colours)
    count = len(set(colours.tolist()))
    converged = False
    rounds = 0
    while rounds < MAX_ROUNDS:
        ids = pd.factorize(colours)[0].astype("int64")
        edges["c"] = ids[edges["v"].to_numpy()]
        item = edges.groupby(["d", "m", "cnt", "c"]).ngroup().to_numpy().astype("int64")
        order = np.lexsort((item, edges["u"].to_numpy()))
        u_sorted = edges["u"].to_numpy()[order]
        item_sorted = item[order]
        cut = _slices(u_sorted, total)
        new = np.empty(total, dtype=object)
        for i in range(total):
            new[i] = _digest(colours[i], item_sorted[cut[i] : cut[i + 1]].tobytes())
        rounds += 1
        new_count = len(set(new.tolist()))
        colours = new
        if new_count == count:
            converged = True
            break
        count = new_count
    return list(colours[: real.size]), list(colours[real.size :]), rounds, converged


def candidates(
    real_sig: list, other_sig: list, true_index: list[int | None]
) -> tuple[np.ndarray, np.ndarray]:
    sizes: dict = {}
    for s in other_sig:
        sizes[s] = sizes.get(s, 0) + 1
    k = np.array([sizes.get(s, 0) for s in real_sig], dtype="int64")
    ok = np.array(
        [t is not None and other_sig[t] == s for s, t in zip(real_sig, true_index, strict=True)]
    )
    return k, ok


TOP_N = 50


ATTACKS = ("exact_time", "monthly_pattern", "rebuild_match")


def month_bounds(period: Period) -> tuple[int, int]:
    def conv(text):
        y, m = text.split("-")
        return int(y) * 12 + int(m) - 1

    return conv(period.start), conv(period.end)


def top_people(rel: pd.DataFrame, period: Period) -> list[str]:
    lo, hi = month_bounds(period)
    m = month_index(pd.Series(rel["date_utc"]))
    rel = rel.loc[(m >= lo) & (m <= hi)]
    t = pd.to_datetime(rel["date_utc"], utc=True)
    long = pd.concat(
        [
            pd.DataFrame({"p": rel["sender_person"], "t": t}),
            pd.DataFrame({"p": rel["recipient_person"], "t": t}),
        ]
    )
    agg = long.groupby("p")["t"].agg(["size", "min", "max"]).reset_index()
    agg = agg.sort_values(["size", "min", "max"], ascending=[False, True, True])
    if len(agg) <= TOP_N:
        return list(agg["p"])
    edge = agg.iloc[TOP_N - 1]
    tied = (agg["size"] == edge["size"]) & (agg["min"] == edge["min"]) & (agg["max"] == edge["max"])
    last = max(TOP_N, int(np.flatnonzero(tied.to_numpy()).max()) + 1)
    return list(agg["p"].iloc[:last])


class Attacked(NamedTuple):
    k: dict
    ok: dict
    rounds: int
    converged: bool


def run_attacks(rel: pd.DataFrame, labels: dict[str, str], period: Period) -> dict[str, Attacked]:
    lo, hi = month_bounds(period)
    real = Side(rel)
    other = Side(rel, labels)
    true_index = [other.index.get(labels.get(n, n)) for n in real.names]
    scale = int(real.n.max()) + 1 if len(real.n) else 1
    out = {}

    def pack(name, real_sig, other_sig, rounds=0, converged=True):
        k, ok = candidates(real_sig, other_sig, true_index)
        out[name] = Attacked(
            dict(zip(real.names, k, strict=True)),
            dict(zip(real.names, ok, strict=True)),
            rounds,
            converged,
        )

    pack("exact_time", exact_time(real, scale), exact_time(other, scale))
    pack("monthly_pattern", monthly_vectors(real, lo, hi), monthly_vectors(other, lo, hi))
    sig_r, sig_o, rounds, converged = refine(real, other, lo, hi)
    pack("rebuild_match", sig_r, sig_o, rounds, converged)
    return out


def stats(pop: list[str], attacked: Attacked) -> dict:
    n = len(pop)
    present = [attacked.k[p] for p in pop if p in attacked.k]
    ks = np.array(present, dtype="int64")
    reid = sum(1 for p in pop if p in attacked.k and attacked.k[p] == 1 and attacked.ok[p])
    return {
        "n": n,
        "reid": reid,
        "k1": int((ks == 1).sum()),
        "k2_9": int(((ks >= 2) & (ks <= 9)).sum()),
        "k10": int((ks >= 10).sum()),
        "removed": n - len(present),
        "median_k": float(np.median(ks)) if len(ks) else None,
    }
