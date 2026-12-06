import collections
import re
import tarfile

from enron_net import synth

SENT = re.compile(r"maildir/([a-z0-9-]+)/sent/\d+\.")


def parse(data: bytes):
    head = data.decode("utf-8").split("\n\n", 1)[0]
    fields = {}
    for line in head.splitlines():
        key, _, value = line.partition(": ")
        fields[key] = value
    return fields


def sent_rows(corpus):
    rows = []
    for path, data in corpus.items():
        m = SENT.fullmatch(path)
        if m:
            f = parse(data)
            recipients = [a.strip() for k in ("To", "Cc") for a in f.get(k, "").split(",") if a]
            month = re.search(r"(\w{3}) (\d{4})", f["Date"])
            assert month is not None
            rows.append((m.group(1), f["Date"], month[2], recipients))
    return rows


def test_same_seed_same_bytes(corpus, tmp_path):
    again = synth.build_corpus()
    assert again == corpus
    a = synth.pack_files(corpus, tmp_path / "a.tar.gz").read_bytes()
    b = synth.pack_files(again, tmp_path / "b.tar.gz").read_bytes()
    assert a == b


def test_other_seed_other_content(corpus):
    assert synth.build_corpus(seed=1) != corpus


def test_forty_fake_people():
    crowd = synth.people()
    assert len(crowd) == 40
    assert all("Synth" in p.name for p in crowd)
    assert len({p.address for p in crowd}) == 40


def test_twenty_four_months_and_planted_month():
    months = synth.months()
    assert months[0] == "2000-01" and months[-1] == "2001-12" and len(months) == 24
    assert synth.PLANTED_MONTH == "2001-12"


def test_every_mailbox_has_enough_sent_per_month(corpus):
    import datetime as dt

    counts = collections.Counter()
    for path, data in corpus.items():
        if SENT.fullmatch(path):
            stamp = parse(data)["Date"].split(" (")[0]
            d = (
                dt.datetime.strptime(stamp, "%a, %d %b %Y %H:%M:%S -0800")
                if stamp[5] != " "
                else None
            )
            sent = SENT.fullmatch(path)
            assert sent is not None and d is not None
            counts[(sent[1], d.strftime("%Y-%m"))] += 1
    assert len({k[0] for k in counts}) == 40
    assert len({k[1] for k in counts}) == 24
    assert min(v for (_, m), v in counts.items() if m < synth.PLANTED_MONTH) >= 20
    assert all(10 <= v <= 12 for (_, m), v in counts.items() if m >= synth.PLANTED_MONTH)


def test_planted_change_is_visible(corpus):
    import datetime as dt

    before, after = [], []
    outside_before = outside_after = total_before = total_after = 0
    for path, data in corpus.items():
        if not SENT.fullmatch(path):
            continue
        f = parse(data)
        stamp = f["Date"].split(" (")[0].replace(" -0800", "")
        d = dt.datetime.strptime(stamp, "%a, %d %b %Y %H:%M:%S")
        rec = [a.strip() for k in ("To", "Cc") for a in f.get(k, "").split(",") if a]
        out = any(not a.endswith("@enron.com") for a in rec)
        if d.strftime("%Y-%m") >= synth.PLANTED_MONTH:
            after.append(len(rec))
            outside_after += out
            total_after += 1
        else:
            before.append(len(rec))
            outside_before += out
            total_before += 1
    assert total_after < total_before / 10
    assert outside_after / total_after > 2 * outside_before / total_before


def test_real_layout_and_headers(corpus):
    owners = set()
    for path, data in corpus.items():
        m = re.fullmatch(r"maildir/([a-z0-9-]+)/(sent|inbox)/\d+\.", path)
        assert m, path
        owners.add(m.group(1))
        f = parse(data)
        assert {"Message-ID", "Date", "From", "Subject", "X-From"} <= set(f)
        assert "SUBJECT-SENTINEL" in f["Subject"]
        assert b"BODY-SENTINEL" in data
    assert len(owners) == 40


def test_archive_roundtrip(tmp_path):
    path = synth.write_archive(tmp_path / "s.tar.gz", seed=5)
    with tarfile.open(path) as tar:
        names = [m.name for m in tar.getmembers()]
    assert set(names) == set(synth.build_corpus(seed=5))


def test_write_maildir(tmp_path, corpus):
    out = synth.write_maildir(tmp_path / "m", seed=5)
    first = next(iter(synth.build_corpus(seed=5)))
    assert (out / first).exists()
