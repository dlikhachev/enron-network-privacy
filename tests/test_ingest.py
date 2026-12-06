import datetime as dt
import json
import os
import re
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path

import pyarrow.parquet as pq
import pytest

from enron_net import codes, config, ingest, keys, leakscan, schema, synth
from helpers import EXPECTED, FIXTURES, ROOT

EDGE = Path(__file__).parent / "fixtures" / "ingest" / "maildir"
EDGE_NAMES = sorted(p.name.rstrip(".") for p in EDGE.rglob("*") if p.is_file())
EDGE_ORDER = sorted(
    f"maildir/{p.relative_to(EDGE).as_posix()}" for p in EDGE.rglob("*") if p.is_file()
)
EDGE_IDS = {Path(n).name.rstrip("."): i for i, n in enumerate(EDGE_ORDER)}
UTC = dt.UTC
REAL_NAMES = (
    "alice",
    "bob",
    "carol",
    "testperson",
    "samplesmith",
    "exampleton",
    "edge-a",
    "edge-b",
)


ALL = json.loads((EXPECTED / "ingest.json").read_text())
ADDR = ALL["addresses"]


def expected():
    return ALL["run"]


class Result:
    def __init__(self, data: Path, key: bytes):
        self.data = data
        self.key = key
        self.messages = pq.read_table(data / "work" / "messages.parquet")
        self.recipients = pq.read_table(data / "work" / "recipients.parquet")
        self.lookup = pq.read_table(data / "private" / "lookup.parquet")
        self.xnames = pq.read_table(data / "private" / "xnames.parquet")
        self.mailboxes = pq.read_table(data / "private" / "mailboxes.parquet")
        self.report = json.loads((data / "work" / "report" / "ingest.json").read_text())

    def message(self, name: str) -> dict:
        return self.messages.to_pylist()[EDGE_IDS[name]]

    def recipient_rows(self, name: str) -> list[dict]:
        msg_id = EDGE_IDS[name]
        return [r for r in self.recipients.to_pylist() if r["msg_id"] == msg_id]

    def cells(self, block_id: str) -> dict:
        block = next(b for b in self.report["blocks"] if b["id"] == block_id)
        if block["type"] == "text":
            return {k: v["value"] for k, v in block["cells"].items()}
        return {
            row[0]: row[1]["value"] if len(row) == 2 else [c["value"] for c in row[1:]]
            for row in block["rows"]
        }

    def texts(self, zone: str) -> str:
        out = []
        for path in sorted((self.data / zone).rglob("*")):
            if path.suffix == ".parquet":
                for row in pq.read_table(path).to_pylist():
                    out.extend(str(v) for v in row.values())
            elif path.is_file():
                out.append(path.read_text())
        return "\n".join(out)


def run_ingest(
    tmp_path, archive, key_path=None, name="data", xnames: str | None = "test"
) -> Result:
    data = tmp_path / name
    with pytest.MonkeyPatch.context() as mp:
        if xnames:
            mp.setattr(config, "XNAMES", xnames)
        mp.setenv("DATA_DIR", str(data))
        mp.setenv("RAW", str(archive))
        if key_path:
            mp.setenv("ENRON_KEY_FILE", str(key_path))
        ingest.run()
        key = keys.load_key(config.key_path())
    return Result(data, key)


@pytest.fixture(scope="module")
def edge_archive(tmp_path_factory):
    return synth.pack_directory(EDGE, tmp_path_factory.mktemp("edge") / "edge.tar.gz")


@pytest.fixture(scope="module")
def module_key(tmp_path_factory):
    folder = tmp_path_factory.mktemp("modkey")
    folder.chmod(0o700)
    return keys.create_key(folder / "hmac.key")


@pytest.fixture(scope="module")
def edge(tmp_path_factory, edge_archive, module_key) -> Result:
    return run_ingest(tmp_path_factory.mktemp("edge_run"), edge_archive, module_key)


@pytest.fixture(scope="module")
def main_fixture(tmp_path_factory, module_key) -> Result:
    root = tmp_path_factory.mktemp("main_run")
    archive = synth.pack_directory(FIXTURES, root / "main.tar.gz")
    return run_ingest(root, archive, module_key)


def pack(tmp_path, files: Mapping[str, str | bytes], name="custom") -> Path:
    data = {k: v.encode() if isinstance(v, str) else v for k, v in files.items()}
    return synth.pack_files(data, tmp_path / f"{name}.tar.gz")


def simple(extra="", date="Mon, 5 Mar 2001 10:15:00 -0800") -> str:
    return (
        f"Date: {date}\nFrom: {ADDR['sender']}\nTo: {ADDR['target']}\n{extra}"
        "Subject: SUBJECT-SENTINEL s\n\nBODY-SENTINEL b\n"
    )


def test_columns_match_schema(edge):
    for zone_file, table in (
        ("messages.parquet", edge.messages),
        ("recipients.parquet", edge.recipients),
        ("lookup.parquet", edge.lookup),
        ("xnames.parquet", edge.xnames),
        ("mailboxes.parquet", edge.mailboxes),
    ):
        spec = schema.BY_NAME[zone_file]
        assert table.column_names == [c for c, _ in spec.columns]
    kind = edge.messages.schema.field("date_utc").type
    assert kind.tz == "UTC" and kind.unit in ("s", "ms")
    assert all(
        v is None or v.microsecond == 0 for v in edge.messages.column("date_utc").to_pylist()
    )


def test_row_counts_match_expected(edge, main_fixture):
    exp = expected()
    for label, result in (("edge", edge), ("main", main_fixture)):
        want = exp[label]
        assert result.messages.num_rows == want["messages"]
        assert result.recipients.num_rows == want["recipients"]
        assert result.lookup.num_rows == want["lookup_rows"]
        assert result.xnames.num_rows == want["xnames_rows"]
        assert result.mailboxes.num_rows == want["mailboxes"]
        assert result.cells("files")["files"] == want["files"]
        assert result.cells("fields") == want["fields"]
        assert result.cells("addresses") == want["addresses"]
        assert result.cells("dates") == want["dates"]
        assert result.cells("reader") == want["reader"]
        assert result.cells("recipients_per_message") == want["recipients_per_message"]


def test_main_fixture_matches_reference_parse(main_fixture):
    from email import policy
    from email.parser import BytesHeaderParser
    from email.utils import getaddresses

    files = sorted(p for p in FIXTURES.rglob("*") if p.is_file())
    total = inside = 0
    for p in files:
        msg = BytesHeaderParser(policy=policy.compat32).parsebytes(p.read_bytes())
        for _, a in getaddresses(msg.get_all("To", []) + msg.get_all("Cc", [])):
            if a.strip():
                total += 1
                inside += config.classify_address(a).status == "inside"
    assert main_fixture.recipients.num_rows == total
    assert sum(main_fixture.recipients.column("is_inside").to_pylist()) == inside
    assert main_fixture.messages.num_rows == len(files)
    ids = main_fixture.messages.column("msg_id").to_pylist()
    assert ids == list(range(len(files)))


def test_mailbox_codes(edge):
    rows = edge.mailboxes.to_pylist()
    assert [r["mailbox_path"] for r in rows] == ["edge-a", "edge-b"]
    for r in rows:
        assert r["mailbox_code"] == codes.mailbox_code(edge.key, r["mailbox_path"])
    assert edge.message("lf")["mailbox_code"] == codes.mailbox_code(edge.key, "edge-a")
    assert edge.message("bcc")["mailbox_code"] == codes.mailbox_code(edge.key, "edge-b")


def test_sentinels_and_body_from_never_reach_outputs(edge, main_fixture):
    for result in (edge, main_fixture):
        text = result.texts("work") + result.texts("private")
        for marker in (
            *config.MARKERS,
            "body-leak",
            ADDR["body_from"],
            "Message-ID",
            "fake.example",
        ):
            assert marker not in text


def test_body_from_is_not_the_sender(edge):
    lookup = {r["address_norm"] for r in edge.lookup.to_pylist()}
    assert ADDR["alice"] in lookup
    assert not any("body-leak" in a or "nobody" in a for a in lookup)
    sender = codes.addr_code(edge.key, ADDR["alice"])
    assert edge.message("lf")["sender_addr_code"] == sender


def addr(edge, norm):
    return codes.addr_code(edge.key, norm)


def org(edge, domain):
    return codes.org_code(edge.key, domain)


def test_inside_address_forms(edge):
    inside_org = org(edge, "enron.com")
    norms = [tuple(x) for x in ALL["inside_forms"]]
    rows = edge.recipient_rows("addr_inside")
    assert [r["position"] for r in rows] == list(range(len(norms)))
    kinds = {
        (r["address_norm"], r["source_field"]): r["addr_kind"] for r in edge.lookup.to_pylist()
    }
    for row, (norm, kind) in zip(rows, norms, strict=True):
        assert row["kind"] == "to"
        assert row["is_inside"] and row["addr_valid"]
        assert row["addr_code"] == addr(edge, norm)
        assert row["org_code"] == inside_org
        assert kinds[(norm, "to")] == kind


def test_outside_and_invalid_address_forms(edge):
    rows = edge.recipient_rows("addr_outside")
    want = [
        ("bad", None),
        ("bad", None),
        ("bad", None),
        ("outside", "enron.com.example"),
        ("outside", "enrononline.com"),
        ("outside", "partner.example"),
        ("bad", None),
        ("bad", None),
        ("bad", None),
        ("bad", None),
        ("outside", "partner.example"),
        ("outside", "partner.example"),
        ("outside", "partner.example"),
    ]
    assert [r["kind"] for r in rows] == ["to"] * 12 + ["cc"]
    assert len(rows) == len(want)
    for row, (status, domain) in zip(rows, want, strict=True):
        assert row["addr_code"] is None
        assert row["is_inside"] is False
        assert row["addr_valid"] is (status == "outside")
        assert row["org_code"] == (org(edge, domain) if domain else None)
    addresses = {r["address_norm"] for r in edge.lookup.to_pylist()}
    assert not any("partner" in a or "enrononline" in a or "localhost" in a for a in addresses)
    assert not any(a.endswith(("enron.colm", "renron.com", "enron.co")) for a in addresses)
    assert all(r["addr_code"] is not None for r in edge.lookup.to_pylist())


def test_exchange_ending_in_enron_com_is_exchange_and_matches_smtp_copy(edge):
    (smtp,) = edge.recipient_rows("pair_smtp")
    (exch,) = edge.recipient_rows("pair_exchange")
    assert smtp["addr_code"] == addr(edge, ADDR["pat"])
    assert exch["addr_code"] == addr(edge, ADDR["exchange_pair"])
    assert smtp["addr_code"] != exch["addr_code"]
    assert smtp["org_code"] == exch["org_code"] == org(edge, "enron.com")
    kinds = {r["address_norm"]: r["addr_kind"] for r in edge.lookup.to_pylist()}
    assert kinds[ADDR["exchange_pair"]] == "exchange"


def utc(*parts):
    return dt.datetime(*parts, tzinfo=UTC)


@pytest.mark.parametrize(
    ("name", "status", "when"),
    [
        ("date_plus0100", "ok", utc(2001, 3, 5, 9, 15, 0)),
        ("date_minus0800", "ok", utc(2001, 3, 5, 18, 15, 0)),
        ("date_nooffset", "no_offset", utc(2001, 3, 5, 10, 15, 30)),
        ("date_year0001", "out_of_range", None),
        ("date_year2044", "out_of_range", None),
        ("date_garbage", "unparsable", None),
        ("date_missing", "missing", None),
        ("date_edge_1998", "out_of_range", None),
        ("date_edge_2002", "out_of_range", None),
    ],
)
def test_dates(edge, name, status, when):
    msg = edge.message(name)
    assert msg["date_status"] == status
    assert msg["date_utc"] == when


def test_out_of_range_sides(edge):
    dates = edge.cells("dates")
    assert dates["out_of_range_before"] == 2
    assert dates["out_of_range_after"] == 2
    assert dates["out_of_range"] == 4


def test_work_files_hold_no_raw_dates_or_offsets(edge):
    text = edge.texts("work")
    assert not re.search(r"\b(Mon|Tue|Sat|Mar|Feb|PST|CET)\b|[+-]0[01]00", text)


def rows_without_id(rows):
    return [{k: v for k, v in r.items() if k != "msg_id"} for r in rows]


def test_crlf_and_lf_give_identical_rows(edge):
    lf, crlf = edge.message("lf"), edge.message("crlf")
    assert {k: v for k, v in lf.items() if k != "msg_id"} == {
        k: v for k, v in crlf.items() if k != "msg_id"
    }
    assert rows_without_id(edge.recipient_rows("lf")) == rows_without_id(
        edge.recipient_rows("crlf")
    )
    assert len(edge.recipient_rows("lf")) == 2


def test_reader_counts(edge):
    reader = edge.cells("reader")
    assert reader["latin1"] == 1
    assert reader["capped"] == 1
    assert reader["duplicates"] == 2
    assert reader["skipped_lines"] == 2


def test_oversized_header_is_cut_and_late_fields_are_lost(edge):
    rows = edge.recipient_rows("oversized")
    assert [r["kind"] for r in rows] == ["to"]
    assert "late.cc" not in edge.texts("private") + edge.texts("work")
    assert edge.message("oversized")["date_status"] == "ok"


def test_first_cc_wins(edge):
    rows = edge.recipient_rows("dupcc")
    assert [(r["kind"], r["addr_code"]) for r in rows] == [
        ("to", addr(edge, ADDR["bob"])),
        ("cc", addr(edge, ADDR["carol"])),
    ]
    assert "second.cc" not in edge.texts("private")
    assert edge.message("dupcc")["date_utc"] == utc(2001, 3, 5, 9, 15, 0)


def test_latin1_file_is_read(edge):
    msg = edge.message("latin1")
    assert msg["date_status"] == "ok"
    assert msg["sender_addr_code"] == addr(edge, ADDR["alice"])
    values = {r["raw_value"] for r in edge.xnames.to_pylist()}
    assert "Alice Test\u00e9person" in values


def test_folded_to_header(edge):
    assert len(edge.recipient_rows("folded")) == 3


def test_files_without_headers_or_sender(edge):
    empty = edge.message("empty_head")
    assert empty["date_status"] == "missing"
    assert empty["sender_valid"] is False and empty["sender_is_inside"] is False
    assert empty["sender_addr_code"] is None and empty["sender_org_code"] is None
    assert edge.recipient_rows("empty_head") == []
    assert edge.message("no_from")["sender_valid"] is False
    assert len(edge.recipient_rows("no_blank_line")) == 1


def test_junk_header_line_leaves_no_trace_in_work(tmp_path):
    base = pack(tmp_path, {"maildir/edge-a/inbox/1.": simple()}, "base")
    junk = pack(tmp_path, {"maildir/edge-a/inbox/1.": simple("Dear Testname: hi\n")}, "junk")
    a = run_ingest(tmp_path, base, name="a")
    b = run_ingest(tmp_path, junk, name="b")
    assert "testname" not in b.texts("work").lower() and "dear" not in b.texts("work").lower()
    assert b.cells("fields")["unknown"] == a.cells("fields")["unknown"] + 1
    for block in ("files", "recipients_per_message", "addresses", "dates", "reader"):
        assert a.cells(block) == b.cells(block)
    assert {k: v for k, v in a.cells("fields").items() if k != "unknown"} == {
        k: v for k, v in b.cells("fields").items() if k != "unknown"
    }
    assert a.messages.to_pylist() == b.messages.to_pylist()


def test_unknown_names_never_appear_in_report(edge):
    report_text = json.dumps(edge.report)
    assert "testname" not in report_text.lower()
    assert set(edge.cells("fields")) == {*config.KNOWN_FIELDS, "unknown"}


def test_bcc_is_not_read(edge):
    assert set(edge.recipients.column("kind").to_pylist()) <= {"to", "cc"}
    everything = edge.texts("work") + edge.texts("private")
    assert "secret.bcc" not in everything and "Bccname" not in everything
    assert edge.cells("fields")["bcc"] == 1
    assert len(edge.recipient_rows("bcc")) == 1
    fields = json.loads((edge.data / "private" / "ingest_fields.json").read_text())
    assert "secret" not in json.dumps(fields["bcc"])


def test_xnames_keep_and_drop(tmp_path, edge_archive, module_key):
    kept_run = run_ingest(tmp_path, edge_archive, module_key, "keep", xnames="keep")
    assert {r["field"] for r in kept_run.xnames.to_pylist()} == {"x_from", "x_to", "x_cc"}
    dropped = run_ingest(tmp_path, edge_archive, module_key, "drop", xnames="drop")
    assert {r["field"] for r in dropped.xnames.to_pylist()} == {"x_from"}
    assert dropped.messages.num_rows == len(EDGE_IDS)


def test_default_mode_stores_only_x_from(tmp_path, edge_archive, module_key):
    assert config.XNAMES == "drop"
    default = run_ingest(tmp_path, edge_archive, module_key, "default", xnames=None)
    assert {r["field"] for r in default.xnames.to_pylist()} == {"x_from"}


def test_xnames_rows_are_sorted_and_private(edge):
    rows = edge.xnames.to_pylist()
    assert rows == sorted(rows, key=lambda r: (r["msg_id"], r["field"]))
    assert "Bob Samplesmith" in {r["raw_value"] for r in rows}
    assert "Samplesmith" not in edge.texts("work")


def test_work_zone_has_no_addresses_or_names(edge, main_fixture):
    for result in (edge, main_fixture):
        text = result.texts("work")
        assert "@" not in text
        for name in REAL_NAMES:
            assert name not in text.lower()
        findings, full = leakscan.scan_paths([result.data / "work"], result.data / "private")
        assert full and findings == []


def test_lookup_rows_are_sorted_and_only_inside(edge):
    rows = edge.lookup.to_pylist()
    assert rows == sorted(rows, key=lambda r: (r["address_norm"], r["source_field"]))
    assert {r["source_field"] for r in rows} <= {"from", "to", "cc"}
    bob = next(r for r in rows if r["address_norm"] == ADDR["bob"])
    assert bob["display_name"] == "Bob Samplesmith" and bob["n_seen"] > 1
    jane = next(r for r in rows if r["address_norm"] == ADDR["jane"])
    assert jane["display_name"] == "Doe, Jane"


def test_lookup_display_name_is_most_common_with_first_seen_tie(tmp_path):
    def mail(name):
        return f"From: {name} <{ADDR['sender']}>\nTo: {ADDR['target']}\n\nx\n"

    files = {
        f"maildir/edge-a/inbox/{i}.": mail(n)
        for i, n in enumerate(["First Name", "Second Name", "Second Name", "Third Name"])
    }
    result = run_ingest(tmp_path, pack(tmp_path, files))
    row = next(r for r in result.lookup.to_pylist() if r["source_field"] == "from")
    assert (row["display_name"], row["n_seen"]) == ("Second Name", 4)
    tie = {k: v for k, v in files.items() if k.endswith(("0.", "1."))}
    tied = run_ingest(tmp_path, pack(tmp_path, tie, "tie"), name="tie")
    row = next(r for r in tied.lookup.to_pylist() if r["source_field"] == "from")
    assert row["display_name"] == "First Name"


def test_ingest_fields_file(edge):
    fields = json.loads((edge.data / "private" / "ingest_fields.json").read_text())
    assert fields["date"]["count"] == edge.cells("fields")["date"]
    assert "dear testname" in fields
    for info in fields.values():
        assert info["count"] >= 1
        assert len(info["examples"]) <= 3
        for key in info["shapes"]:
            assert not re.search(
                r"[A-Za-z0-8]", key.replace("x", "").replace("9", "").replace("(other)", "")
            )
    assert fields["subject"]["examples"] == []
    assert "SUBJECT" not in json.dumps(fields)


def test_codes_are_16_hex(edge):
    for col in ("sender_addr_code", "sender_org_code", "mailbox_code"):
        for v in edge.messages.column(col).to_pylist():
            assert v is None or re.fullmatch(r"[0-9a-f]{16}", v)


def test_other_key_changes_every_code(tmp_path, edge, edge_archive):
    folder = tmp_path / "otherkey"
    folder.mkdir(mode=0o700)
    other_key = keys.create_key(folder / "hmac.key")
    other = run_ingest(tmp_path, edge_archive, other_key, "other")
    assert other.key != edge.key
    code_columns = {
        "messages": ("mailbox_code", "sender_addr_code", "sender_org_code"),
        "recipients": ("addr_code", "org_code"),
        "lookup": ("addr_code",),
        "mailboxes": ("mailbox_code",),
    }
    for table, cols in code_columns.items():
        a, b = getattr(edge, table), getattr(other, table)
        assert a.drop_columns(list(cols)).equals(b.drop_columns(list(cols)))
        for col in cols:
            for x, y in zip(a.column(col).to_pylist(), b.column(col).to_pylist(), strict=True):
                assert (x is None) == (y is None)
                assert x != y or x is None


def run_cli(tmp_path, archive, key_path, seed, name):
    data = tmp_path / name
    env = {
        **os.environ,
        "PYTHONHASHSEED": str(seed),
        "DATA_DIR": str(data),
        "RAW": str(archive),
        "ENRON_KEY_FILE": str(key_path),
    }
    proc = subprocess.run(
        [sys.executable, "-m", "enron_net.ingest"],
        cwd=ROOT, env=env, capture_output=True, text=True,
    )  # fmt: skip
    assert proc.returncode == 0, proc.stderr
    return data


def test_same_key_twice_gives_identical_files(tmp_path, edge_archive, module_key):
    one = run_cli(tmp_path, edge_archive, module_key, 1, "one")
    two = run_cli(tmp_path, edge_archive, module_key, 2, "two")
    files = [p.relative_to(one) for p in sorted(one.rglob("*")) if p.is_file()]
    assert len(files) == 7
    for rel in files:
        assert (one / rel).read_bytes() == (two / rel).read_bytes(), rel


def test_output_files_exist_where_the_contract_says(edge):
    private = {p.name for p in (edge.data / "private").iterdir()}
    work = {p.name for p in (edge.data / "work").rglob("*") if p.is_file()}
    assert private == {
        "lookup.parquet",
        "mailboxes.parquet",
        "xnames.parquet",
        "ingest_fields.json",
    }
    assert work == {"messages.parquet", "recipients.parquet", "ingest.json"}
    assert edge.report["step"] == "ingest" and edge.report["title"] == "Data read"
    assert "time" not in {b["id"] for b in edge.report["blocks"]}
    assert edge.report["params"]["broken_max_share"] == ingest.BROKEN_MAX_SHARE


def test_key_with_bad_permissions_is_refused(
    tmp_path, edge_archive, module_key, monkeypatch, capsys
):
    loose = tmp_path / "loose.key"
    loose.write_bytes(module_key.read_bytes())
    loose.chmod(0o644)
    monkeypatch.setenv("ENRON_KEY_FILE", str(loose))
    monkeypatch.setenv("RAW", str(edge_archive))
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    with pytest.raises(keys.KeyFileError):
        ingest.run()
    assert ingest.main() == 1
    assert not (tmp_path / "data").exists()
    assert loose.read_bytes().hex() not in capsys.readouterr().err


def many(count: int, bad: int = 0) -> dict[str, str]:
    files = {f"maildir/edge-{i % 2}/inbox/{i}.": simple() for i in range(count)}
    for i in range(bad):
        files[f"maildir/edge-1/inbox/{i * 2 + 1}."] = simple("X-Mark: broken\n")
    return files


def break_marked(monkeypatch):
    real = ingest.read_header

    def flaky(data, cap):
        if b"X-Mark: broken" in data:
            raise ValueError(ADDR["alice"])
        return real(data, cap)

    monkeypatch.setattr(ingest, "read_header", flaky)


def test_broken_file_is_counted_and_run_continues(tmp_path, module_key, monkeypatch):
    break_marked(monkeypatch)
    result = run_ingest(tmp_path, pack(tmp_path, many(200, 1)), module_key)
    assert result.cells("files")["broken"] == 1
    block = next(b for b in result.report["blocks"] if b["id"] == "files")
    assert block["cells"]["broken"]["n_people"] == 1
    assert result.messages.num_rows == 199
    assert result.messages.column("msg_id").to_pylist() == list(range(199))
    assert result.report["params"]["broken_max_share"] == 0.01


def test_too_many_broken_files_stop_the_run(tmp_path, monkeypatch, capsys):
    break_marked(monkeypatch)
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("RAW", str(pack(tmp_path, many(200, 3))))
    assert ingest.main() == 1
    err = capsys.readouterr().err
    assert "IngestError" in err and "@" not in err
    assert not (tmp_path / "data" / "work").exists()


def test_fault_in_parser_prints_nothing_sensitive(tmp_path, edge_archive, monkeypatch, capsys):
    def boom(data, cap):
        raise RuntimeError(f"{ADDR['alice']} edge-a SUBJECT-SENTINEL")

    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("RAW", str(edge_archive))
    monkeypatch.setattr(ingest, "read_header", boom)
    assert ingest.main() == 1
    out = capsys.readouterr()
    assert "IngestError" in out.err
    assert "@" not in out.out + out.err and "edge" not in out.out + out.err


def test_cli_stage_runs_ingest(tmp_path, edge_archive, module_key):
    env = {
        **os.environ,
        "DATA_DIR": str(tmp_path / "data"),
        "RAW": str(edge_archive),
        "ENRON_KEY_FILE": str(module_key),
    }
    proc = subprocess.run(
        [sys.executable, "-m", "enron_net", "ingest"],
        cwd=ROOT, env=env, capture_output=True, text=True,
    )  # fmt: skip
    assert proc.returncode == 0, proc.stderr
    assert "not implemented" not in proc.stderr
    assert (tmp_path / "data" / "work" / "messages.parquet").exists()
    assert "@" not in proc.stdout + proc.stderr


def test_offsets_out_of_range_are_unparsable(tmp_path, module_key):
    dates = [
        "Mon, 5 Mar 2001 10:15:00 +9999",
        "Mon, 5 Mar 2001 10:15:00 +0099",
        "5 Mar 2001 10:15:00 -0000",
    ]
    files = {f"maildir/edge-a/inbox/{i}.": simple(date=d) for i, d in enumerate(dates)}
    result = run_ingest(tmp_path, pack(tmp_path, files), module_key)
    assert [m["date_status"] for m in result.messages.to_pylist()] == [
        "unparsable",
        "unparsable",
        "no_offset",
    ]


def test_subject_and_bcc_are_counted_by_name_only(edge):
    fields = json.loads((edge.data / "private" / "ingest_fields.json").read_text())
    for name in ("subject", "bcc"):
        assert fields[name]["count"] >= 1
        assert fields[name]["shapes"] == {} and fields[name]["examples"] == []


def test_fault_after_parsing_prints_only_the_error_class(
    tmp_path, edge_archive, monkeypatch, capsys
):
    def boom(table, path):
        raise RuntimeError(f"{ADDR['alice']} edge-a")

    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("RAW", str(edge_archive))
    monkeypatch.setattr(ingest, "write_parquet", boom)
    assert ingest.main() == 1
    err = capsys.readouterr().err
    assert "RuntimeError" in err
    assert "@" not in err and "edge" not in err and "Traceback" not in err


def test_code_collision_stops_the_run_without_naming_input(
    tmp_path, edge_archive, monkeypatch, capsys
):
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("RAW", str(edge_archive))
    monkeypatch.setattr(codes, "addr_code", lambda key, address: "0" * 16)
    assert ingest.main() == 1
    err = capsys.readouterr().err
    assert "IngestError" in err
    assert "@" not in err and "enron" not in err
    assert not (tmp_path / "data" / "work").exists()


def test_archive_is_streamed_and_non_mail_members_are_ignored(tmp_path):
    files = {
        "maildir/edge-a/inbox/1.": simple(),
        "README": "not mail\n",
        "maildir/top-level-file": f"From: {ADDR['top']}\n\n",
    }
    result = run_ingest(tmp_path, pack(tmp_path, files))
    assert result.messages.num_rows == 1
    assert result.mailboxes.num_rows == 1


def test_counts_group_by_distinct_mailboxes(edge):
    block = next(b for b in edge.report["blocks"] if b["id"] == "files")
    assert block["cells"]["files"] == {"value": len(EDGE_IDS), "n_people": 2}
