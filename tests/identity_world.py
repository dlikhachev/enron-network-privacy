import json
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from enron_net import codes, identity, schema
from helpers import at

KEY = b"k" * 32
OTHER_KEY = b"z" * 32
DOMAIN = "enron.com"
EXCH = "/" + "o=" + "enron" + "/" + "ou=na" + "/" + "cn=recip" + "ients" + "/" + "cn="
IMCEA = "imcea" + "notes-"
LOTUS_SUFFIX = "@" + "ect"


def exch(alias: str) -> str:
    return EXCH + alias


def imcea(escaped_name: str) -> str:
    return at(IMCEA + escaped_name, DOMAIN)


def lotus_slash(name: str) -> str:
    return name + "/hou/" + "ect"


def kind_of(norm: str) -> str:
    if norm.startswith(EXCH[:3]):
        return "exchange"
    if "@" not in norm or norm.startswith(IMCEA) or norm.endswith(LOTUS_SUFFIX):
        return "lotus"
    return "smtp"


def letters(i: int) -> str:
    out = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        out = chr(97 + r) + out
    return out


class World:
    def __init__(self):
        self.addrs: dict[str, dict] = {}
        self.mails: list[dict] = []
        self.boxes: list[str] = []

    def addr(self, norm, frm=None, to=None, cc=None):
        self.addrs[norm] = {"from": frm, "to": to, "cc": cc, "kind": kind_of(norm)}
        return norm

    def mail(self, sender, to=(), cc=(), box="box-a", outside=0, mass=False, x_from=None,
             x_to=None, x_cc=None):  # fmt: skip
        if box not in self.boxes:
            self.boxes.append(box)
        self.mails.append(dict(sender=sender, to=list(to), cc=list(cc), box=box, outside=outside,
                               mass=mass, x_from=x_from, x_to=x_to, x_cc=x_cc))  # fmt: skip

    def code(self, norm, key=KEY):
        return codes.addr_code(key, norm)

    def write(self, root: Path, key=KEY):
        private, work = root / "private", root / "work"
        c = lambda n: self.code(n, key)  # noqa: E731
        lookup = [
            (c(n), n, a["kind"], a[f], f, 1)
            for n, a in sorted(self.addrs.items())
            for f in ("from", "to", "cc")
            if a[f]
        ]
        lookup += [(c(n), n, a["kind"], None, "from", 1) for n, a in sorted(self.addrs.items())
                   if not (a["from"] or a["to"] or a["cc"])]  # fmt: skip
        xrows, msgs, recs, emails, erec = [], [], [], [], []
        for i, m in enumerate(self.mails, start=1):
            inside_sender = m["sender"] is not None
            sender_code = c(m["sender"]) if inside_sender else None
            msgs.append((i, codes.mailbox_code(key, m["box"]), None, "ok", sender_code))
            pos = 0
            inside = [(k, a) for k, lst in (("to", m["to"]), ("cc", m["cc"])) for a in lst]
            for k, a in inside:
                recs.append((i, k, pos, c(a), True))
                pos += 1
            for _ in range(m["outside"]):
                recs.append((i, "to", pos, None, False))
                pos += 1
            for f, v in (("x_from", m["x_from"]), ("x_to", m["x_to"]), ("x_cc", m["x_cc"])):
                if v:
                    xrows.append((i, f, v))
            if not inside_sender:
                continue
            cat = "outside_only" if not inside else ("mixed" if m["outside"] else "internal")
            emails.append((i, pd.Timestamp("2001-03-01", tz="UTC"), c(m["sender"]), cat,
                           len(inside) + m["outside"], m["mass"]))  # fmt: skip
            if cat != "outside_only":
                erec += [(i, k, c(a)) for k, a in inside]
        frames = {
            "lookup.parquet": pd.DataFrame(lookup, columns=[
                "addr_code", "address_norm", "addr_kind", "display_name", "source_field",
                "n_seen"]),
            "mailboxes.parquet": pd.DataFrame(
                [(b, codes.mailbox_code(key, b)) for b in self.boxes],
                columns=["mailbox_path", "mailbox_code"]),
            "xnames.parquet": pd.DataFrame(xrows, columns=["msg_id", "field", "raw_value"]),
            "messages.parquet": pd.DataFrame(msgs, columns=[
                "msg_id", "mailbox_code", "date_utc", "date_status", "sender_addr_code"]),
            "recipients.parquet": pd.DataFrame(recs, columns=[
                "msg_id", "kind", "position", "addr_code", "is_inside"]),
            "emails.parquet": pd.DataFrame(emails, columns=[
                "email_id", "date_utc", "sender_addr_code", "category", "n_recipients", "is_mass"]),
            "email_recipients.parquet": pd.DataFrame(
                erec, columns=["email_id", "kind", "addr_code"]),
        }  # fmt: skip
        for name, df in frames.items():
            folder = private if schema.BY_NAME[name].zone == schema.PRIVATE else work
            folder.mkdir(parents=True, exist_ok=True)
            pq.write_table(pa.Table.from_pandas(df, preserve_index=False), folder / name)
        return private, work


def run_world(world, root, key=KEY, mode="test"):
    private, work = world.write(root, key)
    report = identity.run(key=key, private=private, work=work, mode=mode)
    return Out(world, private, work, key, report)


class Out:
    def __init__(self, world, private, work, key, report):
        self.world, self.private, self.work, self.key, self.report = (
            world, private, work, key, report)  # fmt: skip
        self.persons = pq.read_table(private / "persons.parquet").to_pandas()
        self.by_code = {self.world.code(n, key): n for n in world.addrs}

    def groups(self) -> set[frozenset[str]]:
        out: dict[str, set[str]] = {}
        for r in self.persons.itertuples():
            out.setdefault(r.person_code, set()).add(self.by_code[r.addr_code])
        return {frozenset(v) for v in out.values()}

    def joined(self, *norms) -> bool:
        return any(set(norms) <= g for g in self.groups())

    def rule(self, norm):
        row = self.persons[self.persons.addr_code == self.world.code(norm, self.key)]
        return row.join_rule.iloc[0]

    def table(self, name, zone="work"):
        return pq.read_table((self.work if zone == "work" else self.private) / name).to_pandas()

    def unclear(self):
        df = self.table("unclear.parquet", "private")
        return {(r.name_key, r.reason) for r in df.itertuples()}

    def block(self, id_):
        return next(b for b in self.report["blocks"] if b["id"] == id_)


def dump(report) -> str:
    return json.dumps(report, sort_keys=True)


def world_from_maildir() -> World:
    from email import policy
    from email.parser import BytesHeaderParser
    from email.utils import getaddresses

    from enron_net import config
    from helpers import FIXTURES

    w = World()
    for path in sorted(p for p in FIXTURES.rglob("*") if p.is_file()):
        msg = BytesHeaderParser(policy=policy.default).parsebytes(path.read_bytes())
        found = {}
        outside = 0
        for field in ("from", "to", "cc"):
            found[field] = []
            for name, addr in getaddresses([str(h) for h in msg.get_all(field, [])]):
                got = config.classify_address(addr)
                if got.status == "inside":
                    found[field].append((name or None, addr.strip().lower(), got.kind))
                elif field != "from":
                    outside += 1
        for field, rows in found.items():
            for name, addr, kind in rows:
                entry = w.addrs.setdefault(
                    addr, dict(kind=kind, **{"from": None, "to": None, "cc": None})
                )
                entry[field] = entry[field] or name
        if not found["from"]:
            continue
        w.mail(
            found["from"][0][1],
            to=[a for _n, a, _k in found["to"]],
            cc=[a for _n, a, _k in found["cc"]],
            box=path.relative_to(FIXTURES).parts[0],
            outside=outside,
            x_from=msg.get("X-From"),
            x_to=msg.get("X-To"),
            x_cc=msg.get("X-cc"),
        )
    return w
