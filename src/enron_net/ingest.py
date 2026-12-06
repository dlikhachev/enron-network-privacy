import json
import os
import sys
import tarfile
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, cast

import pyarrow as pa
import pyarrow.parquet as pq

from . import codes, config, keys, leakscan, schema
from ._ingest_parse import (
    Header,
    normalize,
    parse_date,
    read_header,
    shape,
    split_addresses,
)

TS = pa.timestamp("s", tz="UTC")
TYPES = {"code": pa.string(), "str": pa.string(), "int": pa.int64(), "bool": pa.bool_(), "ts": TS}
INVALID_CLASSES = ("no_at", "no_dot", "typo", "group", "other_exchange", "other")
DATE_STATUSES = ("ok", "no_offset", "out_of_range", "unparsable", "missing")
RECIPIENT_BUCKETS = ((0, 0), (1, 1), (2, 4), (5, 9), (10, 19), (20, 49), (50, None))
MAX_SHAPES = 1000
MAX_NAMES = 5000
BROKEN_MAX_SHARE = 0.01
COUNT_ONLY_FIELDS = ("subject", "bcc")
SHAPES_SHOWN = 20
EXAMPLES_SHOWN = 3
EXAMPLE_WIDTH = 200
X_FIELDS = {"x-from": "x_from", "x-to": "x_to", "x-cc": "x_cc"}
INSIDE_ORG = "enron.com"
EXAMPLE_FIELDS = ("date", "from", "to", "cc", "x-from", "x-to", "x-cc")


class IngestError(Exception):
    pass


class Tally:
    def __init__(self):
        self.count: Counter = Counter()
        self.people: dict = defaultdict(set)

    def add(self, key, mailbox: int, n: int = 1) -> None:
        self.count[key] += n
        self.people[key].add(mailbox)

    def cell(self, key) -> dict:
        return {
            "value": self.count[key],
            "n_people": len(self.people[key]) if key in self.people else 0,
        }


class Coder:
    def __init__(self, key: bytes):
        self.key = key
        self.seen: dict[tuple[str, str], str] = {}

    def code(self, make, value: str) -> str:
        code = make(self.key, value)
        token = (make.__name__, code)
        known = self.seen.setdefault(token, value)
        if known != value:
            raise IngestError("code collision")
        return code


class Address:
    __slots__ = ("norm", "kind", "status", "addr_code", "org_code", "invalid")

    def __init__(self, norm, kind, status, addr_code, org_code, invalid):
        self.norm = norm
        self.kind = kind
        self.status = status
        self.addr_code = addr_code
        self.org_code = org_code
        self.invalid = invalid

    @property
    def inside(self) -> bool:
        return self.status == "inside"

    @property
    def valid(self) -> bool:
        return self.status != "bad"


def invalid_class(norm: str, got: config.AddressClass) -> str:
    if norm.startswith("/o="):
        return "other_exchange"
    if norm.endswith(";") or (":" in norm and "@" not in norm):
        return "group"
    if "@" not in norm:
        return "no_at"
    local, _, domain = norm.rpartition("@")
    domain = domain.strip(".")
    if not local or not domain:
        return "other"
    if "." not in domain:
        return "no_dot"
    if got.domain and config.is_typo_domain(got.domain):
        return "typo"
    return "other"


class Resolver:
    def __init__(self, coder: Coder):
        self.coder = coder
        self.cache: dict[str, Address] = {}

    def resolve(self, raw: str) -> Address:
        norm = normalize(raw)
        hit = self.cache.get(norm)
        if hit is None:
            hit = self.cache[norm] = self._build(norm)
        return hit

    def _build(self, norm: str) -> Address:
        if norm.startswith("/o=") and norm.endswith("@enron.com"):
            norm = norm[: -len("@enron.com")]
        got = config.classify_address(norm)
        addr_code = org_code = None
        invalid = None
        if got.status == "inside":
            addr_code = self.coder.code(codes.addr_code, norm)
            org_code = self.coder.code(codes.org_code, INSIDE_ORG)
        elif got.status == "outside":
            if got.domain:
                org_code = self.coder.code(codes.org_code, got.domain)
        else:
            invalid = invalid_class(norm, got)
        return Address(norm, got.kind, got.status, addr_code, org_code, invalid)


class FieldShapes:
    def __init__(self, examples: bool):
        self.show = examples
        self.count_only = False
        self.files = 0
        self.shapes: dict[str, int] = {}
        self.examples: dict[str, str] = {}

    def add(self, value: str) -> None:
        self.files += 1
        if self.count_only:
            return
        key = shape(value)
        if key in self.shapes:
            self.shapes[key] += 1
        elif len(self.shapes) < MAX_SHAPES:
            self.shapes[key] = 1
            if self.show:
                self.examples[key] = value[:EXAMPLE_WIDTH]
        else:
            self.shapes["(other)"] = self.shapes.get("(other)", 0) + 1

    def summary(self) -> dict:
        ranked = sorted(self.shapes.items(), key=lambda kv: -kv[1])
        rare = sorted(
            (kv for kv in self.shapes.items() if kv[0] in self.examples), key=lambda kv: kv[1]
        )
        return {
            "count": self.files,
            "shapes": dict(ranked[:SHAPES_SHOWN]),
            "examples": [self.examples[k] for k, _ in rare[:EXAMPLES_SHOWN]],
        }


class Names:
    def __init__(self):
        self.rows: dict[tuple[str, str], list] = {}

    def add(self, addr: Address, field: str, name: str | None) -> None:
        row = self.rows.get((addr.norm, field))
        if row is None:
            row = self.rows[(addr.norm, field)] = [addr, 0, {}]
        row[1] += 1
        if name:
            row[2][name] = row[2].get(name, 0) + 1


def bucket_label(low: int, high: int | None) -> str:
    if high is None:
        return f"{low}+"
    return str(low) if low == high else f"{low}-{high}"


class State:
    def __init__(self, key: bytes):
        self.coder = Coder(key)
        self.resolver = Resolver(self.coder)
        self.mailboxes: dict[str, int] = {}
        self.mailbox_codes: list[str] = []
        self.msg: dict[str, list] = {
            c: []
            for c in (
                "msg_id", "mailbox_code", "date_utc", "date_status", "sender_addr_code",
                "sender_org_code", "sender_is_inside", "sender_valid",
            )
        }  # fmt: skip
        self.rec: dict[str, list] = {
            c: []
            for c in (
                "msg_id", "kind", "position", "addr_code", "org_code", "is_inside", "addr_valid",
            )
        }  # fmt: skip
        self.xnames: list[tuple[int, str, str]] = []
        self.names = Names()
        self.fields: dict[str, FieldShapes] = {}
        self.files = 0
        self.broken = Tally()
        self.known = Tally()
        self.recipients_per_message = Tally()
        self.senders = Tally()
        self.recipients = Tally()
        self.dates = Tally()
        self.reader = Tally()

    def field(self, name: str) -> "FieldShapes":
        if name not in self.fields and len(self.fields) >= MAX_NAMES:
            name = "(other)"
        track = self.fields.get(name)
        if track is None:
            track = self.fields[name] = FieldShapes(name in EXAMPLE_FIELDS)
            track.count_only = name in COUNT_ONLY_FIELDS
        return track

    def mailbox(self, owner: str) -> int:
        idx = self.mailboxes.get(owner)
        if idx is None:
            idx = self.mailboxes[owner] = len(self.mailboxes)
            self.mailbox_codes.append(self.coder.code(codes.mailbox_code, owner))
        return idx


def record_address(tally: Tally, addr: Address, mailbox: int) -> None:
    if addr.status == "bad":
        tally.add("invalid", mailbox)
        tally.add("invalid:" + (addr.invalid or "other"), mailbox)
    else:
        tally.add(addr.status, mailbox)


def process(state: State, owner: str, data: bytes) -> None:
    mailbox = state.mailbox(owner)
    header: Header = read_header(data, config.MAX_HEADER_BYTES)
    fields = header.fields
    msg_id = len(state.msg["msg_id"])
    code = state.mailbox_codes[mailbox]

    parsed = parse_date(fields.get("date"), config.YEAR_MIN, config.YEAR_MAX)
    sender = None
    sender_name = None
    entries = split_addresses(fields.get("from", ""))
    if entries:
        sender = state.resolver.resolve(entries[0][0])
        sender_name = entries[0][1]
    to_cc = [
        (kind, state.resolver.resolve(raw), name)
        for kind in ("to", "cc")
        for raw, name in split_addresses(fields.get(kind, ""))
    ]

    state.files += 1
    state.reader.add("files", mailbox)
    if header.capped:
        state.reader.add("capped", mailbox)
    if header.latin1:
        state.reader.add("latin1", mailbox)
    if header.duplicates:
        state.reader.add("duplicates", mailbox, header.duplicates)
    if header.skipped:
        state.reader.add("skipped_lines", mailbox, header.skipped)
    for name, value in fields.items():
        label = name if name in config.KNOWN_FIELDS else "unknown"
        state.known.add(label, mailbox)
        state.field(name).add(value)

    state.dates.add(parsed.status, mailbox)
    if parsed.side:
        state.dates.add("out_of_range_" + parsed.side, mailbox)
    if sender is None:
        state.reader.add("no_sender", mailbox)
    else:
        record_address(state.senders, sender, mailbox)
        if sender.inside:
            state.names.add(sender, "from", sender_name)

    m = state.msg
    m["msg_id"].append(msg_id)
    m["mailbox_code"].append(code)
    m["date_utc"].append(parsed.value)
    m["date_status"].append(parsed.status)
    m["sender_addr_code"].append(sender.addr_code if sender else None)
    m["sender_org_code"].append(sender.org_code if sender else None)
    m["sender_is_inside"].append(bool(sender and sender.inside))
    m["sender_valid"].append(bool(sender and sender.valid))

    r = state.rec
    for position, (kind, addr, name) in enumerate(to_cc):
        r["msg_id"].append(msg_id)
        r["kind"].append(kind)
        r["position"].append(position)
        r["addr_code"].append(addr.addr_code)
        r["org_code"].append(addr.org_code)
        r["is_inside"].append(addr.inside)
        r["addr_valid"].append(addr.valid)
        record_address(state.recipients, addr, mailbox)
        if addr.inside:
            state.names.add(addr, kind, name)
    count = len(to_cc)
    for low, high in RECIPIENT_BUCKETS:
        if count >= low and (high is None or count <= high):
            state.recipients_per_message.add(bucket_label(low, high), mailbox)

    for name in ("x-from",) if config.XNAMES == "drop" else X_FIELDS:
        value = fields.get(name)
        if value:
            state.xnames.append((msg_id, X_FIELDS[name], value))


def stream(archive: Path, state: State) -> None:
    with tarfile.open(archive, mode="r|gz") as tar:
        for member in tar:
            cast(Any, tar).members = []
            if not member.isfile():
                continue
            parts = member.name.split("/")
            if len(parts) < 3 or parts[0] != "maildir":
                continue
            try:
                handle = tar.extractfile(member)
                if handle is None:
                    raise OSError("unreadable")
                data = handle.read(config.MAX_HEADER_BYTES + 1)
                process(state, parts[1], data)
            except IngestError:
                raise
            except Exception:
                state.broken.add("broken", state.mailbox(parts[1]))


def column(values: list, kind: str) -> pa.Array:
    return pa.array(values, type=TYPES[kind])


def table(spec_name: str, columns: dict[str, list]) -> pa.Table:
    spec = schema.BY_NAME[spec_name]
    arrays = [column(columns[name], kind) for name, kind in spec.columns]
    return pa.table(arrays, names=[name for name, _ in spec.columns])


def write_parquet(tbl: pa.Table, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    pq.write_table(tbl, tmp)
    os.replace(tmp, path)


def write_json(obj: dict, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=True) + "\n")
    os.replace(tmp, path)


def lookup_columns(state: State) -> dict[str, list]:
    cols: dict[str, list] = {
        c: []
        for c in (
            "addr_code",
            "address_norm",
            "addr_kind",
            "display_name",
            "source_field",
            "n_seen",
        )
    }
    for (norm, field), (addr, n, names) in sorted(state.names.rows.items()):
        best = max(names, key=names.get) if names else None
        cols["addr_code"].append(addr.addr_code)
        cols["address_norm"].append(norm)
        cols["addr_kind"].append(addr.kind)
        cols["display_name"].append(best)
        cols["source_field"].append(field)
        cols["n_seen"].append(n)
    return cols


def cell_rows(tally: Tally, labels) -> list:
    return [[label, tally.cell(label)] for label in labels]


def build_report(state: State) -> dict:
    address_labels = ["inside", "outside", "invalid"]
    invalid_labels = ["invalid:" + c for c in INVALID_CLASSES]
    date_labels = [*DATE_STATUSES, "out_of_range_before", "out_of_range_after"]
    reader_labels = ["capped", "latin1", "duplicates", "skipped_lines", "no_sender"]
    field_labels = [*config.KNOWN_FIELDS, "unknown"]
    bucket_labels = [bucket_label(*b) for b in RECIPIENT_BUCKETS]
    return {
        "step": "ingest",
        "title": "Data read",
        "params": {
            "max_header_bytes": config.MAX_HEADER_BYTES,
            "year_min": config.YEAR_MIN,
            "year_max": config.YEAR_MAX,
            "broken_max_share": BROKEN_MAX_SHARE,
        },
        "blocks": [
            {
                "id": "files",
                "type": "text",
                "template": "{files} files read, {broken} could not be read and were skipped.",
                "cells": {
                    "files": state.reader.cell("files"),
                    "broken": state.broken.cell("broken"),
                },
            },
            {
                "id": "fields",
                "type": "table",
                "columns": ["field", "files"],
                "rows": cell_rows(state.known, field_labels),
            },
            {
                "id": "recipients_per_message",
                "type": "table",
                "columns": ["recipients", "messages"],
                "rows": cell_rows(state.recipients_per_message, bucket_labels),
            },
            {
                "id": "addresses",
                "type": "table",
                "columns": ["class", "senders", "recipients"],
                "rows": [
                    [label, state.senders.cell(label), state.recipients.cell(label)]
                    for label in [*address_labels, *invalid_labels]
                ],
            },
            {
                "id": "dates",
                "type": "table",
                "columns": ["status", "messages"],
                "rows": cell_rows(state.dates, date_labels),
            },
            {
                "id": "reader",
                "type": "table",
                "columns": ["count", "files"],
                "rows": cell_rows(state.reader, reader_labels),
            },
        ],
    }


def run(archive: Path | None = None) -> dict:
    key = keys.load_key(config.key_path())
    archive = archive or config.raw_path()
    state = State(key)
    stream(archive, state)
    broken = state.broken.count["broken"]
    if broken and broken / (broken + state.files) > BROKEN_MAX_SHARE:
        raise IngestError("too many unreadable files")

    private, work = config.private_dir(), config.work_dir()
    write_parquet(
        table(
            "mailboxes.parquet",
            {
                "mailbox_path": sorted(state.mailboxes),
                "mailbox_code": [
                    state.mailbox_codes[state.mailboxes[o]] for o in sorted(state.mailboxes)
                ],
            },
        ),
        private / "mailboxes.parquet",
    )
    write_parquet(table("lookup.parquet", lookup_columns(state)), private / "lookup.parquet")
    xn = sorted(state.xnames, key=lambda row: (row[0], row[1]))
    write_parquet(
        table(
            "xnames.parquet",
            {
                "msg_id": [r[0] for r in xn],
                "field": [r[1] for r in xn],
                "raw_value": [r[2] for r in xn],
            },
        ),
        private / "xnames.parquet",
    )
    write_json(
        {name: track.summary() for name, track in sorted(state.fields.items())},
        private / "ingest_fields.json",
    )
    write_parquet(table("messages.parquet", state.msg), work / "messages.parquet")
    write_parquet(table("recipients.parquet", state.rec), work / "recipients.parquet")
    report = build_report(state)
    write_json(report, work / "report" / "ingest.json")
    return report


def main(argv: list[str] | None = None) -> int:
    started = time.perf_counter()
    try:
        report = run()
        findings, _ = leakscan.scan_paths([config.work_dir()])
    except keys.KeyFileError as exc:
        print(f"ingest: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"ingest: failed ({type(exc).__name__})", file=sys.stderr)
        return 1
    if findings:
        print(
            f"ingest: leak scan found {len(findings)} problem(s) in the work folder",
            file=sys.stderr,
        )
        return 1
    files = report["blocks"][0]["cells"]["files"]["value"]
    print(f"ingest: {files} files read in {time.perf_counter() - started:.1f} s", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
