import collections
import json
import re
import tarfile
from email import policy
from email.parser import BytesHeaderParser
from email.utils import getaddresses, parsedate_to_datetime

import pytest

from enron_net import config
from helpers import EXPECTED, FIXTURES

REAL_SURNAMES = set(
    "lay skilling fastow kaminski delainey shackleton kitchen arnold beck causey dasovich derrick "
    "forney fossum germany giron grigsby haedicke hayslett horton hyatt kean keavey lavorato "
    "lokay lucci mccarty mcconnell nemec panus perlingiere platter presto quenet quigley "
    "reitmeyer rodrigue ruscitti sager salisbury semperger shankman shively solberg staab "
    "steffes stokley storey sturm swerzbin symes tholt tycholiz whalley whitt zipper zufferli "
    "lenhart merriss corman crandell".split()
)
FILES = sorted(p for p in FIXTURES.rglob("*") if p.is_file())


def expected(step):
    return json.loads((EXPECTED / f"{step}.json").read_text())


def _year(date: str) -> str:
    found = re.search(r"\b(\d{4})\b", date)
    assert found is not None
    return found[1]


def parse(path):
    raw = path.read_bytes()
    return BytesHeaderParser(policy=policy.compat32).parsebytes(raw), raw


def addresses(msg, *fields):
    values = []
    for field in fields:
        values += msg.get_all(field, [])
    return [a.strip().lower() for _, a in getaddresses(values) if a.strip()]


def status(address):
    return config.classify_address(address).status


def is_inside(address):
    return status(address) == "inside"


def unique_emails():
    merged = {}
    for path in FILES:
        msg, _ = parse(path)
        sender = addresses(msg, "From")[0]
        when = parsedate_to_datetime(msg["Date"].split(" (")[0])
        utc = (when.utctimetuple()[:6]) if when.tzinfo else when.timetuple()[:6]
        to_cc = frozenset(addresses(msg, "To", "Cc"))
        entry = merged.setdefault(
            (sender, utc, to_cc),
            {
                "all": set(),
                "mailboxes": set(),
                "year": int(_year(msg["Date"])),
                "tag": msg["Message-ID"],
            },
        )
        entry["all"] |= set(addresses(msg, "To", "Cc"))
        entry["mailboxes"].add(path.relative_to(FIXTURES).parts[0])
    return merged


def test_ingest_counts():
    exp = expected("ingest")
    assert len(FILES) == exp["files"]
    owners = sorted({p.relative_to(FIXTURES).parts[0] for p in FILES})
    assert len(owners) == exp["mailboxes"]
    per_owner = {o: sum(1 for p in FILES if p.relative_to(FIXTURES).parts[0] == o) for o in owners}
    assert per_owner == exp["files_per_mailbox"]
    folders = {p.relative_to(FIXTURES).parts[1] for p in FILES}
    assert len(folders) == exp["folder_names"]
    ids = {parse(p)[0]["Message-ID"] for p in FILES}
    assert len(ids) == exp["unique_message_ids"]
    bcc_files = sum("\nBcc:" in p.read_text(encoding="utf-8") for p in FILES)
    assert bcc_files == exp["files_with_bcc_header"]


def test_layout_is_owner_folder_number():
    for p in FILES:
        rel = p.relative_to(FIXTURES).parts
        assert len(rel) == 3 and re.fullmatch(r"\d+\.", rel[2])


def test_every_body_and_subject_has_markers():
    for p in FILES:
        msg, raw = parse(p)
        assert config.MARKERS[1] in msg["Subject"], p
        head, _, body = raw.decode("utf-8").partition("\n\n")
        assert config.MARKERS[0] in body, p
        assert config.MARKERS[0] not in head and config.MARKERS[1] not in body


def test_every_body_has_a_fake_from_line():
    for p in FILES:
        body = p.read_text(encoding="utf-8").partition("\n\n")[2]
        assert re.search(r"^From: body-leak@example\.net$", body, re.M), p


def test_no_real_enron_surnames():
    for p in FILES:
        words = set(re.findall(r"[a-z]+", p.read_text(encoding="utf-8").lower()))
        assert not words & REAL_SURNAMES, p


def test_clean_counts_match_reference_parse():
    exp = expected("clean")
    emails = unique_emails()
    assert len(emails) == exp["unique_emails"]
    bad = [e for e in emails.values() if not config.YEAR_MIN <= e["year"] <= config.YEAR_MAX]
    assert len(bad) == exp["bad_dates"]
    good = [e for e in emails.values() if e not in bad]
    assert sum(1 for e in good if not e["all"]) == exp["no_recipients"]
    assert (
        sum(1 for e in good if e["all"] and all(status(a) == "bad" for a in e["all"]))
        == (exp["bad_address_only"])
    )
    kinds = {"outside": 0, "inside_to_outside": 0, "mixed": 0, "kept": 0}
    for (sender, _, _), e in emails.items():
        valid = {a for a in e["all"] if status(a) != "bad"}
        if e in bad or not valid:
            continue
        inside = {a for a in valid if is_inside(a)}
        if not is_inside(sender):
            kinds["outside"] += 1
        elif not inside:
            kinds["inside_to_outside"] += 1
        else:
            kinds["kept"] += 1
            kinds["mixed"] += bool(valid - inside)
    assert kinds["outside"] == exp["outside_to_outside"]
    assert kinds["inside_to_outside"] == exp["inside_to_outside_only"]
    assert kinds["mixed"] == exp["mixed_inside_outside"]
    assert kinds["kept"] == exp["kept_in_network"]
    three = sum(1 for e in emails.values() if len(e["mailboxes"]) == 3)
    assert three == exp["emails_with_three_mailboxes"]


def test_edge_cases_are_present():
    texts = {p: p.read_text(encoding="utf-8") for p in FILES}
    joined = "\n".join(texts.values())
    assert sum(1 for t in texts.values() if re.search(r"^To: .*,\n\t", t, re.M)) >= 1
    assert "/O=ENRON/OU=NA/CN=RECIPIENTS/CN=" in joined
    assert "IMCEANOTES-" in joined
    assert 'From: "Testperson, Alice"' in joined
    assert "Alice B. Testperson" in joined
    assert joined.count('"Pat Doublename"') >= 2
    assert "Müller, Zoë" in joined
    assert "Date: Mon, 1 Jan 0001" in joined and "Feb 2044" in joined
    assert "+0100" in joined and "-0700" in joined
    assert "@ect.enron.com" in joined and "@enron.net" in joined and "@enron.co.uk" in joined
    assert "@enron.colm" in joined
    assert "/HOU/ECT@ECT" in joined


def test_bcc_sender_copy_and_recipient_copy_of_same_email():
    tag = "<e3-bcc-equals-cc@fake.example>"
    copies = [t for t in (p.read_text(encoding="utf-8") for p in FILES) if tag in t]
    with_bcc = [t for t in copies if re.search(r"^Bcc:", t, re.M)]
    assert len(copies) == 2 and len(with_bcc) == 1
    assert "carol" in with_bcc[0].split("Bcc:")[1].split("\n")[0]


def test_bcc_is_never_read_so_bcc_only_email_has_no_recipients():
    with_bcc = [p for p in FILES if re.search(r"^Bcc:", p.read_text(encoding="utf-8"), re.M)]
    assert len(with_bcc) == expected("ingest")["files_with_bcc_header"]
    for p in with_bcc:
        msg, _ = parse(p)
        assert msg["Bcc"]
    merged = unique_emails()
    bcc_only = [e for e in merged.values() if e["tag"] == "<e13-bcc-only@fake.example>"]
    assert len(bcc_only) == 1 and bcc_only[0]["all"] == set()
    assert expected("clean")["bcc_only_email_has_no_recipients"] == 1


def test_bcc_only_and_no_recipient_emails():
    by_tag = {}
    for p in FILES:
        msg, _ = parse(p)
        by_tag[msg["Message-ID"]] = msg
    bcc_only = by_tag["<e13-bcc-only@fake.example>"]
    assert bcc_only["To"] is None and bcc_only["Bcc"] is not None
    nobody = by_tag["<e14-no-recipients@fake.example>"]
    assert not addresses(nobody, "To", "Cc", "Bcc")


def test_identity_expectations_are_consistent_with_fixture():
    exp = expected("identity")
    inside, bad, outside_orgs, kinds = set(), set(), set(), collections.Counter()
    for p in FILES:
        msg, _ = parse(p)
        for a in addresses(msg, "From", "To", "Cc"):
            got = config.classify_address(a)
            if got.status == "inside" and a not in inside:
                kinds[got.kind] += 1
            if got.status == "inside":
                inside.add(a)
            elif got.status == "bad":
                bad.add(a)
            elif got.domain:
                outside_orgs.add(got.domain)
    outside_orgs.discard("example.net")
    assert len(inside) == exp["inside_addresses"]
    assert len(bad) == exp["bad_addresses"]
    assert len(outside_orgs) == exp["outside_organizations"]
    assert dict(kinds) == exp["address_kinds"]
    assert exp["persons"] == 15


def test_archive_has_real_layout(fixture_archive):
    with tarfile.open(fixture_archive) as tar:
        names = [m.name for m in tar.getmembers() if m.isfile()]
    assert len(names) == expected("ingest")["files"]
    assert all(re.fullmatch(r"maildir/[a-z-]+/[a-z_]+/\d+\.", n) for n in names)


@pytest.mark.parametrize("step", ["ingest", "clean", "identity"])
def test_expected_files_exist(step):
    assert isinstance(expected(step), dict)
