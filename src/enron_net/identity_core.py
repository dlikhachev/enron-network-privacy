from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass

from .identity_names import Name


@dataclass(frozen=True)
class AddrInfo:
    norm: str
    kind: str
    own: Name | None
    displays: frozenset[str]
    names: tuple[Name, ...]
    one_word: tuple[str, ...] = ()


@dataclass(frozen=True)
class Unclear:
    key: str
    reason: str
    addrs: tuple[str, ...]


@dataclass
class Resolution:
    groups: list[list[str]]
    rules: dict[str, str]
    unclear: list[Unclear]


def person_keys(infos: dict[str, AddrInfo], group: Iterable[str]) -> set[str]:
    keys: set[str] = set()
    for code in group:
        info = infos[code]
        if info.own:
            keys.add(info.own.key)
        keys.update(n.key for n in info.names)
    return keys


class _Union:
    def __init__(self, items):
        self.parent = {i: i for i in items}

    def find(self, x):
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[max(ra, rb)] = min(ra, rb)


def resolve(infos: dict[str, AddrInfo], emails: Iterable[Iterable[str]]) -> Resolution:
    emails = [frozenset(e) for e in emails]
    holders: dict[str, set[str]] = defaultdict(set)
    joiners: dict[str, set[str]] = defaultdict(set)
    initials: dict[str, set[str]] = defaultdict(set)
    own_keys: dict[str, set[str]] = defaultdict(set)
    addr_keys: dict[str, set[str]] = {}
    for code, info in infos.items():
        keys: set[str] = set()
        if info.own:
            names = [info.own, *info.names]
            joiners[info.own.key].add(code)
        else:
            names = list(info.names)
        for n in names:
            holders[n.key].add(code)
            keys.add(n.key)
            if n.initial:
                initials[n.key].add(n.initial)
            if info.own:
                own_keys[n.key].add(info.own.key)
            else:
                joiners[n.key].add(code)
        addr_keys[code] = keys

    shared: set[str] = set()
    for e in emails:
        if len(e) < 2:
            continue
        seen: Counter[str] = Counter()
        for code in e:
            seen.update(addr_keys.get(code, ()))
        shared.update(k for k, n in seen.items() if n >= 2)

    unclear: list[Unclear] = []
    blocked: set[str] = set()
    for key in sorted(holders):
        if len(holders[key]) < 2:
            continue
        if len(own_keys[key]) >= 2 or len(initials[key]) >= 2:
            reason = "two_people"
        elif key in shared:
            reason = "same_email"
        else:
            continue
        blocked.add(key)
        unclear.append(Unclear(key, reason, tuple(sorted(holders[key]))))

    uf = _Union(infos)
    used: dict[str, set[str]] = defaultdict(set)
    for key in sorted(joiners):
        members = sorted(joiners[key])
        if key in blocked or len(members) < 2:
            continue
        for m in members[1:]:
            uf.union(members[0], m)
    components: dict[str, list[str]] = defaultdict(list)
    for code in infos:
        components[uf.find(code)].append(code)
    for key in sorted(joiners):
        if key not in blocked and len(joiners[key]) >= 2:
            used[uf.find(next(iter(joiners[key])))].add(key)

    big = {root for root, m in components.items() if len(m) > 1}
    email_bad: set[str] = set()
    for e in emails:
        if len(e) < 2:
            continue
        seen_roots = Counter(uf.find(c) for c in e if c in infos and uf.find(c) in big)
        email_bad.update(r for r, n in seen_roots.items() if n >= 2)

    groups: list[list[str]] = []
    for root in sorted(components, key=lambda r: infos[r].norm):
        members = components[root]
        if len(members) > 1:
            own = {o.key for c in members if (o := infos[c].own)}
            inits = {
                n.initial
                for c in members
                for n in (infos[c].own, *infos[c].names)
                if n and n.initial
            }
            if len(own) >= 2 or len(inits) >= 2 or root in email_bad:
                for key in sorted(used[root]):
                    unclear.append(Unclear(key, "chain", tuple(sorted(members))))
                groups.extend([c] for c in members)
                continue
        groups.append(members)

    groups = [sorted(g, key=lambda c: infos[c].norm) for g in groups]
    groups.sort(key=lambda g: infos[g[0]].norm)
    rules: dict[str, str] = {}
    for g in groups:
        rules.update(_rules(infos, g))
    unclear.sort(key=lambda u: (u.key, u.reason))
    return Resolution(groups, rules, unclear)


def _base(infos, group):
    def rank(code):
        info = infos[code]
        if info.kind == "smtp":
            return (0 if info.own else 1, info.norm)
        return (2 if info.kind == "lotus" else 3, info.norm)

    return min(group, key=rank)


def _rules(infos, group):
    if len(group) == 1:
        return {group[0]: "single"}
    base = _base(infos, group)
    out = {}
    for code in group:
        info = infos[code]
        others = [infos[c] for c in group if c != code]
        if code == base:
            out[code] = "base"
        elif info.kind in ("exchange", "lotus"):
            out[code] = info.kind
        elif any(info.displays & o.displays for o in others):
            out[code] = "same_name"
        elif info.own and any(
            (o.own is not None and o.own.key == info.own.key)
            or info.own.key in {n.key for n in o.names}
            for o in others
        ):
            out[code] = "first_last"
        else:
            out[code] = "name_variant"
    return out
