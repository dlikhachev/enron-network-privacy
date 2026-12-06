import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import UTC, datetime
from email import policy
from email.parser import BytesHeaderParser
from email.utils import getaddresses, parsedate_to_datetime

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from enron_net import clean, config, leakscan, schema
from helpers import EXPECTED, FIXTURES, ROOT

TS = pa.timestamp("s", tz="UTC")
MSG_COLS = (
    "msg_id mailbox_code date_utc date_status sender_addr_code sender_org_code "
    "sender_is_inside sender_valid"
).split()
REC_COLS = "msg_id kind position addr_code org_code is_inside addr_valid".split()
T0 = datetime(2001, 4, 2, 15, 0, 0, tzinfo=UTC)


def code(name, salt=""):
    return hashlib.sha256((salt + name).encode()).hexdigest()[:16]


def ins(name):
    return ("i", name)


def out(org):
    return ("o", org)


BAD = ("bad", "")


class World:
    def __init__(self, salt=""):
        self.salt = salt
        self.msgs = []
        self.recs = []

    def c(self, name):
        return code(name, self.salt)

    def copy(
        self,
        box,
        sender,
        to=(),
        cc=(),
        bcc=(),
        when=T0,
        status="ok",
        sender_valid=True,
        msg_id=None,
    ):
        msg_id = len(self.msgs) + 1 if msg_id is None else msg_id
        inside = sender[0] == "i"
        self.msgs.append(
            dict(
                msg_id=msg_id,
                mailbox_code=self.c("mbx:" + box),
                date_utc=when if status in ("ok", "no_offset") else None,
                date_status=status,
                sender_addr_code=self.c(sender[1]) if inside and sender_valid else None,
                sender_org_code=self.c(sender[1]) if not inside and sender_valid else None,
                sender_is_inside=inside,
                sender_valid=sender_valid,
            )
        )
        for kind, items in (("to", to), ("cc", cc), ("bcc", bcc)):
            for pos, (what, name) in enumerate(items):
                self.recs.append(
                    dict(
                        msg_id=msg_id,
                        kind=kind,
                        position=pos,
                        addr_code=self.c(name) if what == "i" else None,
                        org_code=self.c(name) if what in ("i", "o") else None,
                        is_inside=what == "i",
                        addr_valid=what != "bad",
                    )
                )
        return msg_id

    def write(self, folder):
        folder.mkdir(parents=True, exist_ok=True)
        m = pd.DataFrame(self.msgs, columns=MSG_COLS)
        r = pd.DataFrame(self.recs, columns=REC_COLS)
        m["date_utc"] = pd.to_datetime(m["date_utc"], utc=True).astype("datetime64[s, UTC]")
        types = {"msg_id": pa.int64(), "date_utc": TS, "position": pa.int64()}
        for name, frame in (("messages", m), ("recipients", r)):
            fields = []
            for col in frame.columns:
                if col in types:
                    fields.append((col, types[col]))
                elif frame[col].dtype == bool:
                    fields.append((col, pa.bool_()))
                else:
                    fields.append((col, pa.string()))
            table = pa.Table.from_pandas(frame, schema=pa.schema(fields), preserve_index=False)
            pq.write_table(table, folder / f"{name}.parquet")
        return folder

    def run(self, folder):
        self.write(folder)
        return clean.run(folder)


def flat(rep):
    return {r["name"]: r["cell"] for b in rep["blocks"] for r in b["rows"]}


def block(rep, block_id):
    return next(b for b in rep["blocks"] if b["id"] == block_id)


def read(folder, name):
    return pq.read_table(folder / f"{name}.parquet").to_pandas()


@pytest.fixture
def work(tmp_path):
    return tmp_path / "work"


def alice_to(w, box, who=None, **kw):
    who = who or (ins("bob"),)
    return w.copy(box, ins("alice"), to=who, **kw)


def test_three_copies_one_email(work):
    w = World()
    for box in ("m1", "m2", "m3"):
        alice_to(w, box)
    rep = w.run(work)
    assert len(read(work, "emails")) == 1
    boxes = read(work, "email_mailboxes")
    assert len(boxes) == 3 and set(boxes["email_id"]) == {1}
    assert flat(rep)["copies_merged_away"]["value"] == 2


def test_smtp_and_exchange_forms_are_two_emails_and_one_candidate(work):
    w = World()
    alice_to(w, "m1", who=(ins("bob_smtp"),))
    alice_to(w, "m2", who=(ins("bob_exchange"),))
    rep = w.run(work)
    assert len(read(work, "emails")) == 2
    assert flat(rep)["rule_b_candidates"]["value"] == 1


def test_same_mailbox_overlap_is_not_a_candidate(work):
    w = World()
    alice_to(w, "m1", who=(ins("bob_smtp"),))
    alice_to(w, "m1", who=(ins("bob_exchange"),))
    assert flat(w.run(work))["rule_b_candidates"]["value"] == 0


def test_candidate_needs_same_entry_counts(work):
    w = World()
    alice_to(w, "m1", who=(ins("bob"),))
    alice_to(w, "m2", who=(ins("carol"), ins("dave")))
    assert flat(w.run(work))["rule_b_candidates"]["value"] == 0


def test_three_groups_in_three_mailboxes_make_three_pairs(work):
    w = World()
    for box, who in (("m1", "bob"), ("m2", "carol"), ("m3", "dave")):
        alice_to(w, box, who=(ins(who),))
    assert flat(w.run(work))["rule_b_candidates"]["value"] == 3


def test_different_recipients_two_emails(work):
    w = World()
    alice_to(w, "m1", who=(ins("bob"),))
    alice_to(w, "m1", who=(ins("carol"),))
    rep = w.run(work)
    assert len(read(work, "emails")) == 2
    assert flat(rep)["copies_merged_away"]["value"] == 0


def test_outside_senders_key_on_org(work):
    w = World()
    w.copy("m1", out("org1"), to=(ins("bob"),))
    w.copy("m2", out("org2"), to=(ins("bob"),))
    assert flat(w.run(work))["emails_after_merge"]["value"] == 2
    w = World()
    w.copy("m1", out("org1"), to=(ins("bob"),))
    w.copy("m2", out("org1"), to=(ins("bob"),))
    assert flat(w.run(work))["emails_after_merge"]["value"] == 1


def test_merged_email_keeps_first_copy_recipients(work):
    w = World()
    w.copy("m2", ins("alice"), to=(ins("carol"),), cc=(ins("bob"),), msg_id=2)
    w.copy("m1", ins("alice"), to=(ins("bob"),), cc=(ins("carol"),), msg_id=1)
    w.run(work)
    emails = read(work, "emails")
    assert len(emails) == 1 and emails["n_recipients"][0] == 2
    got = read(work, "email_recipients")
    assert len(got) == 2
    assert dict(zip(got["addr_code"], got["kind"], strict=True)) == {
        w.c("bob"): "to",
        w.c("carol"): "cc",
    }


def test_recipient_kinds_and_to_beats_cc(work):
    w = World()
    w.copy("m1", ins("alice"), to=(ins("bob"),), cc=(ins("bob"), ins("carol")))
    w.run(work)
    got = read(work, "email_recipients")
    assert list(got["kind"]) == ["to", "cc"]
    assert list(got["addr_code"]) == [w.c("bob"), w.c("carol")]
    assert read(work, "emails")["n_recipients"][0] == 2


@pytest.mark.parametrize(
    "status,counted",
    [
        ("ok", False),
        ("no_offset", False),
        ("unparsable", True),
        ("missing", True),
        ("out_of_range", True),
    ],
)
def test_date_status(work, status, counted):
    w = World()
    alice_to(w, "m1", status=status)
    rep = w.run(work)
    assert len(read(work, "emails")) == (0 if counted else 1)
    reasons = flat(rep)
    if counted:
        assert reasons[f"date_{status}"]["value"] == 1
    else:
        assert block(rep, "exclusions")["rows"] == []


def test_bad_sender_bad_recipient_empty_list(work):
    w = World()
    alice_to(w, "m1", who=(ins("bob"), BAD))
    w.copy("m1", ins("alice"), to=(ins("x"),), sender_valid=False)
    w.copy("m1", out("org"), to=(ins("x"),), sender_valid=False)
    w.copy("m1", ins("alice"), to=(BAD,), cc=(BAD,))
    w.copy("m1", ins("alice"), to=())
    w.copy("m1", ins("alice"), to=(), bcc=(ins("bob"),))
    rep = w.run(work)
    reasons = flat(rep)
    assert reasons["bad_sender"]["value"] == 2
    assert reasons["no_recipients"]["value"] == 3
    assert flat(rep)["bad_recipients_dropped"]["value"] == 3
    emails = read(work, "emails")
    assert len(emails) == 1 and emails["n_recipients"][0] == 1
    assert flat(rep)["copies_read"]["value"] == 6


def test_category_table(work):
    w = World()
    w.copy("m1", ins("alice"), to=(ins("bob"),))
    w.copy("m1", ins("alice"), to=(ins("bob"), out("orgA"), out("orgA")))
    w.copy("m1", ins("alice"), to=(out("orgB"),), when=T0.replace(minute=1))
    w.copy("m2", out("orgC"), to=(ins("bob"),))
    w.copy("m2", out("orgD"), to=(out("orgE"),))
    rep = w.run(work)
    emails = read(work, "emails")
    assert list(emails["category"]) == ["internal", "mixed", "outside_only"]
    assert list(emails["n_recipients"]) == [1, 3, 1]
    recs = read(work, "email_recipients")
    assert list(recs["email_id"]) == [1, 2]
    monthly = read(work, "outside_monthly")
    assert len(monthly) == 1
    row = monthly.iloc[0]
    assert row["month"] == "2001-04"
    assert (row["emails_out"], row["emails_in"], row["emails_mixed"], row["outside_only"]) == (
        1,
        1,
        1,
        1,
    )
    assert row["n_outside_orgs"] == 3
    assert row["n_mailboxes"] == 2
    assert (
        flat(rep)["outside_to_inside"]["value"] == 1
        and flat(rep)["outside_to_outside"]["value"] == 1
    )
    assert flat(rep)["dropped_outside_sender"]["value"] == 2
    outside = {w.c(o) for o in ("orgA", "orgB", "orgC", "orgD", "orgE")}
    for name in ("emails", "email_recipients", "email_mailboxes", "outside_monthly"):
        frame = read(work, name)
        for col in frame.select_dtypes(include=["object", "str"]):
            assert not set(frame[col]) & outside, (name, col)
    for name in ("emails", "email_recipients", "email_mailboxes", "outside_monthly"):
        cols = set(read(work, name).columns)
        assert cols == schema.BY_NAME[f"{name}.parquet"].column_names


def test_self_addressed_kept(work):
    w = World()
    alice_to(w, "m1", who=(ins("alice"),))
    w.run(work)
    assert list(read(work, "email_recipients")["addr_code"]) == [w.c("alice")]


def mass_world(sizes):
    w = World()
    for i, n in enumerate(sizes):
        w.copy(
            "m1",
            ins("alice"),
            to=tuple(ins(f"r{j}") for j in range(n)),
            when=T0.replace(minute=i % 60, hour=i // 60),
        )
    return w


def test_mass_one_to_hundred(work):
    w = mass_world(range(1, 101))
    rep = w.run(work)
    assert rep["params"]["T"] == 100
    emails = read(work, "emails")
    assert len(emails) == 100 and emails["is_mass"].sum() == 0
    p99 = np.percentile(emails["n_recipients"], 99, method="linear")
    steps = (20, 50, 100, 200)
    nearest = min(steps, key=lambda t: (abs(t - p99), -t))
    assert nearest == rep["params"]["T"] == 100


@pytest.mark.parametrize(
    "p99,expected",
    [(0, 20), (19, 20), (34.9, 20), (35, 50), (50, 50), (74.9, 50), (75, 100), (149, 100),
     (150, 200), (500, 200)],
)  # fmt: skip
def test_mass_rounding(p99, expected):
    assert clean.mass_threshold([p99] * 10)[1] == expected


def test_mass_marks_and_keeps(work):
    w = mass_world([1] * 99 + [60])
    rep = w.run(work)
    assert rep["params"]["T"] == 20
    emails = read(work, "emails")
    assert len(emails) == 100
    assert list(emails["is_mass"]) == [False] * 99 + [True]
    assert flat(rep)["mass_share"]["value"] == 0.01


def test_mass_override(work, monkeypatch):
    monkeypatch.setattr(config, "MASS_THRESHOLD_OVERRIDE", 5)
    w = mass_world([1, 5, 6])
    rep = w.run(work)
    assert rep["params"]["T"] == 5 and rep["params"]["override"] == 5
    assert list(read(work, "emails")["is_mass"]) == [False, False, True]


def test_bcc_changes_nothing(tmp_path):
    a, b = World(), World()
    for w, bcc in ((a, ()), (b, (ins("zed"), out("orgZ"), BAD))):
        w.copy("m1", ins("alice"), to=(ins("bob"),), bcc=bcc)
        w.copy("m2", ins("alice"), to=(ins("bob"),), bcc=bcc[:1])
    ra, rb = a.run(tmp_path / "a"), b.run(tmp_path / "b")
    assert ra == rb
    for name in ("emails", "email_recipients", "email_mailboxes"):
        pd.testing.assert_frame_equal(read(tmp_path / "a", name), read(tmp_path / "b", name))


def mixed_world(salt=""):
    w = World(salt)
    w.copy("m1", ins("alice"), to=(ins("bob"), out("o1")))
    w.copy("m2", ins("alice"), to=(ins("bob"), out("o1")))
    w.copy("m3", ins("alice"), to=(ins("bob_x"),))
    w.copy("m1", out("o2"), to=(ins("bob"),))
    w.copy("m1", out("o2"), to=(out("o3"),), status="missing")
    w.copy("m2", ins("carol"), to=(ins("bob"),), cc=(BAD, ins("alice")), when=T0.replace(second=30))
    w.copy("m3", ins("carol"), to=(BAD,))
    w.copy("m1", ins("dave"), to=(ins("bob"),), when=T0.replace(hour=9))
    w.copy("m2", ins("dave"), to=(ins("bob_x"),), when=T0.replace(hour=9))
    return w


def reconcile(rep, n_emails):
    assert (
        flat(rep)["copies_read"]["value"]
        == flat(rep)["copies_excluded"]["value"] + flat(rep)["copies_kept"]["value"]
    )
    assert flat(rep)["copies_kept"]["value"] == (
        flat(rep)["emails_after_merge"]["value"] + flat(rep)["copies_merged_away"]["value"]
    )
    assert flat(rep)["emails_after_merge"]["value"] == (
        n_emails + flat(rep)["dropped_outside_sender"]["value"]
    )
    assert (
        sum(r["cell"]["value"] for r in block(rep, "exclusions")["rows"])
        == (flat(rep)["copies_excluded"]["value"])
    )


def test_reconciliation(work):
    rep = mixed_world().run(work)
    reconcile(rep, len(read(work, "emails")))
    assert flat(rep)["copies_read"]["value"] == 9


def test_key_independent(tmp_path):
    out = {}
    for salt in ("", "other-key"):
        w = mixed_world(salt)
        folder = tmp_path / ("k" + salt)
        rep = w.run(folder)
        inverse = {w.c(n): n for n in ("alice", "bob", "bob_x", "carol", "dave")}
        emails = read(folder, "emails")
        recs = read(folder, "email_recipients")
        recs["addr_code"] = recs["addr_code"].map(inverse)
        emails["sender_addr_code"] = emails["sender_addr_code"].map(inverse)
        out[salt] = (rep, emails, recs, read(folder, "outside_monthly"),
                     read(folder, "email_mailboxes").groupby("email_id").size())  # fmt: skip
    a, b = out[""], out["other-key"]
    assert a[0] == b[0]
    for x, y in zip(a[1:4], b[1:4], strict=True):
        pd.testing.assert_frame_equal(x, y)
    pd.testing.assert_series_equal(a[4], b[4])


def test_hash_seed_independent(tmp_path):
    script = (
        "import sys, pathlib; sys.path.insert(0, 'tests');"
        "from test_clean import mixed_world; import hashlib;"
        "w = mixed_world(); w.run(pathlib.Path(sys.argv[1]));"
        "print(hashlib.sha256(b''.join(p.read_bytes() for p in "
        "sorted([*pathlib.Path(sys.argv[1]).glob('*.parquet'),"
        "pathlib.Path(sys.argv[1]) / 'report' / 'clean.json']))).hexdigest())"
    )
    digests = set()
    for seed in ("1", "2", "3"):
        env = {**os.environ, "PYTHONHASHSEED": seed}
        res = subprocess.run(
            [sys.executable, "-c", script, str(tmp_path / seed)],
            cwd=ROOT, env=env, capture_output=True, text=True,
        )  # fmt: skip
        assert res.returncode == 0, res.stderr[-1500:]
        digests.add(res.stdout.strip())
    assert len(digests) == 1


def fixture_world():
    w = World()
    for path in sorted(p for p in FIXTURES.rglob("*") if p.is_file()):
        msg = BytesHeaderParser(policy=policy.compat32).parsebytes(path.read_bytes())
        box = path.relative_to(FIXTURES).parts[0]

        def addrs(field, msg=msg):
            return [a.strip().lower() for _, a in getaddresses(msg.get_all(field, [])) if a.strip()]

        def entry(address):
            got = config.classify_address(address)
            if got.status == "bad":
                return BAD
            return ins(address) if got.status == "inside" else out(got.domain)

        senders = addrs("From")
        when = parsedate_to_datetime(msg["Date"].split(" (")[0])
        found = re.search(r"\b(\d{4})\b", msg["Date"])
        assert found is not None
        year = int(found[1])
        in_range = config.YEAR_MIN <= year <= config.YEAR_MAX
        status = "ok" if in_range else "out_of_range"
        sender = entry(senders[0]) if senders else ins("none")
        w.copy(
            box,
            sender,
            to=[entry(a) for a in addrs("To")],
            cc=[entry(a) for a in addrs("Cc")],
            bcc=[entry(a) for a in addrs("Bcc")],
            when=when.astimezone(UTC) if in_range else T0,
            status=status,
            sender_valid=bool(senders) and sender != BAD,
        )
    return w


def test_fixture_end_to_end(tmp_path):
    work = tmp_path / "work"
    rep = fixture_world().run(work)
    exp = json.loads((EXPECTED / "clean.json").read_text())
    emails = read(work, "emails")
    cats = emails["category"].value_counts().to_dict()
    assert flat(rep)["copies_read"]["value"] == exp["copies_read"]
    assert flat(rep)["copies_merged_away"]["value"] == exp["copies_merged_away"]
    assert flat(rep)["emails_after_merge"]["value"] == exp["emails_after_merge"]
    assert (
        len(emails)
        == exp["emails_in_file"]
        == exp["kept_in_network"] + exp["inside_to_outside_only"]
    )
    assert flat(rep)["date_out_of_range"]["value"] == exp["bad_dates_copies"]
    assert flat(rep)["no_recipients"]["value"] == exp["no_recipients_copies"]
    assert flat(rep)["outside_to_outside"]["value"] == exp["outside_to_outside"]
    assert cats.get("outside_only", 0) == exp["inside_to_outside_only"]
    assert cats.get("mixed", 0) == exp["mixed_inside_outside"]
    sizes = read(work, "email_mailboxes").groupby("email_id").size().value_counts().to_dict()
    assert {str(k): v for k, v in sorted(sizes.items())} == exp["emails_per_mailbox_count"]
    assert rep["params"]["T"] == exp["mass_threshold"]
    reconcile(rep, len(emails))


def clean_keys(node):
    if isinstance(node, dict):
        for k, v in node.items():
            yield k
            yield from clean_keys(v)
    elif isinstance(node, list):
        for v in node:
            yield from clean_keys(v)


def strings(node):
    if isinstance(node, dict):
        for k, v in node.items():
            yield k
            yield from strings(v)
    elif isinstance(node, list):
        for v in node:
            yield from strings(v)
    elif isinstance(node, str):
        yield node


def test_report_has_no_codes_or_long_strings_and_scan_passes(tmp_path):
    work = tmp_path / "work"
    fixture_world().run(work)
    text = (work / "report" / "clean.json").read_text()
    data = json.loads(text)
    names = [r["name"] for b in data["blocks"] for r in b["rows"]]
    longest = max(len(k) for k in [*clean_keys(data), *names])
    for s in strings({k: v for k, v in data.items() if k != "title"}):
        assert len(s) <= longest and not re.fullmatch(r"[0-9a-f]{16}", s)
    findings, _ = leakscan.scan_paths([work], private_dir=tmp_path / "none")
    assert findings == []
    for name in ("emails", "email_recipients", "email_mailboxes", "outside_monthly"):
        assert set(read(work, name).columns) <= schema.allowed_columns(f"{name}.parquet")


def test_empty_input(work):
    rep = World().run(work)
    assert flat(rep)["emails_after_merge"]["value"] == 0 and len(read(work, "emails")) == 0


def test_report_shape(work):
    rep = mixed_world().run(work)
    on_disk = json.loads((work / "report" / "clean.json").read_text())
    assert on_disk == rep
    assert list(rep) == ["step", "title", "params", "blocks"]
    assert rep["step"] == "clean" and rep["title"] == "Noise found"
    assert set(rep["params"]) == {"p99", "T", "override"}
    ids = [b["id"] for b in rep["blocks"]]
    assert len(ids) == len(set(ids))
    for b in rep["blocks"]:
        assert b["type"] == "table"
        for row in b["rows"]:
            assert set(row) == {"name", "cell"}
            assert set(row["cell"]) == {"value", "n_people"}
            assert all(isinstance(v, int | float) for v in row["cell"].values())
    names = flat(rep)
    for needed in ("recipients_p99", "recipients_max", "mass_share", "share_seconds_zero"):
        assert needed in names


def cli_env(tmp_path, archive):
    return {
        **os.environ,
        "DATA_DIR": str(tmp_path / "data"),
        "RAW": str(archive),
    }


def test_cli_clean_after_ingest(tmp_path, fixture_archive, throwaway_key):
    env = {**cli_env(tmp_path, fixture_archive), "ENRON_KEY_FILE": str(throwaway_key)}
    for stage in ("ingest", "clean"):
        proc = subprocess.run(
            [sys.executable, "-m", "enron_net", stage],
            cwd=ROOT, env=env, capture_output=True, text=True,
        )  # fmt: skip
        assert proc.returncode == 0, proc.stderr
        assert "not implemented" not in proc.stderr
    work = tmp_path / "data" / "work"
    assert len(read(work, "emails")) > 0
    rep = json.loads((work / "report" / "clean.json").read_text())
    assert rep["step"] == "clean"
    assert "@" not in proc.stdout + proc.stderr


def test_cli_clean_without_input_prints_error_class_only(tmp_path, throwaway_key):
    env = {**os.environ, "DATA_DIR": str(tmp_path / "data"), "ENRON_KEY_FILE": str(throwaway_key)}
    proc = subprocess.run(
        [sys.executable, "-m", "enron_net", "clean"],
        cwd=ROOT, env=env, capture_output=True, text=True,
    )  # fmt: skip
    assert proc.returncode == 1
    assert re.fullmatch(r"clean: failed \(\w+\)", proc.stderr.strip())
    assert str(tmp_path) not in proc.stderr
