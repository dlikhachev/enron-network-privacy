import json
import os
import re
import subprocess
import sys

import pandas as pd
import pytest

from enron_net import config, identity
from enron_net.identity_names import address_name, name_key, split_names
from helpers import EXPECTED, ROOT, at
from identity_world import (
    KEY,
    OTHER_KEY,
    World,
    dump,
    exch,
    imcea,
    letters,
    lotus_slash,
    run_world,
    world_from_maildir,
)


def a(local, domain="enron.com"):
    return at(local, domain)


def scenario() -> World:
    w = World()
    w.addr(a("kazimir.kowalski"), frm="Kazimir Kowalski")
    w.addr(a("kk"), frm="Kazimir Kowalski")
    w.addr(a("kk2"), frm="Kowalski, Kazimír")
    w.addr(exch("kkow"), frm="Kowalski, Kazimir")
    w.addr(imcea("kazimir+20kowalski+40ect"))
    w.addr(a("pat.a.doublename"), frm="Pat Doublename")
    w.addr(a("pat.b.doublename"), frm="Pat Doublename")
    w.addr(a("sam1"), frm="Sam")
    w.addr(a("sam2"), frm="Sam")
    w.addr(a("lone.person"))
    w.mail(a("lone.person"), to=[a("kk")])
    return w


def test_name_key_rules():
    assert name_key("Doe, John A.") == ("john doe", "a")
    assert name_key("Doé, Jõhn Jr.") == ("john doe", "")
    assert name_key("Sam") is None
    assert name_key(a("jane.doe", "x.org")) is None
    assert name_key(lotus_slash("Jane Doe")) is None
    assert address_name(a("jane.a.doe"), "smtp") == ("jane doe", "a")
    assert address_name(a("jane.doe2"), "smtp") is None
    assert address_name(exch("jdoe"), "exchange") is None
    assert address_name(lotus_slash("jane doe"), "lotus") == ("jane doe", "")
    assert address_name(imcea("jane+20q+20doe+40ect"), "lotus") == ("jane doe", "q")


def test_rule_same_name(tmp_path):
    w = World()
    w.addr(a("john.doe"), frm="John Doe")
    w.addr(a("jd2"), frm="john  DOE")
    out = run_world(w, tmp_path)
    assert out.joined(a("john.doe"), a("jd2"))
    assert out.rule(a("jd2")) == "same_name"
    assert out.rule(a("john.doe")) == "base"


def test_rule_name_variant_accents_and_last_first(tmp_path):
    w = World()
    w.addr(a("kazimir.kowalski"), frm="Kazimir Kowalski")
    w.addr(a("kk2"), frm="Kowalski, Kazimír")
    out = run_world(w, tmp_path)
    assert out.joined(a("kazimir.kowalski"), a("kk2"))
    assert out.rule(a("kk2")) == "name_variant"


def test_rule_exchange(tmp_path):
    w = World()
    ex = exch("jdoe")
    w.addr(a("john.doe"))
    w.addr(ex, frm="Doe, John")
    out = run_world(w, tmp_path)
    assert out.joined(a("john.doe"), ex)
    assert out.rule(ex) == "exchange"


def test_rule_lotus_incl_imceanotes(tmp_path):
    w = World()
    imc = imcea("john+20doe+40ect")
    w.addr(a("john.doe"))
    w.addr(lotus_slash("john doe"))
    w.addr(imc)
    out = run_world(w, tmp_path)
    assert out.joined(a("john.doe"), lotus_slash("john doe"), imc)
    assert out.rule(imc) == "lotus" and out.rule(lotus_slash("john doe")) == "lotus"


def test_rule_first_last(tmp_path):
    w = World()
    w.addr(a("john.doe"))
    w.addr(a("john.doe", "enron.net"))
    out = run_world(w, tmp_path)
    assert out.joined(a("john.doe"), a("john.doe", "enron.net"))
    assert out.rule(a("john.doe", "enron.net")) == "first_last"


def test_middle_initial_against_none_joins(tmp_path):
    w = World()
    w.addr(a("jane.a.doe"))
    w.addr(a("jdoe"), frm="Jane Doe")
    out = run_world(w, tmp_path)
    assert out.joined(a("jane.a.doe"), a("jdoe"))
    w2 = World()
    w2.addr(a("jane.a.doe"))
    w2.addr(a("jane.doe"))
    assert run_world(w2, tmp_path / "b").joined(a("jane.a.doe"), a("jane.doe"))


def test_do_not_merge_two_people_initials(tmp_path):
    w = World()
    w.addr(a("jane.a.doe"), frm="Jane Doe")
    w.addr(a("jane.b.doe"), frm="Jane Doe")
    w.addr(a("jdoe"), frm="Jane Doe")
    out = run_world(w, tmp_path)
    assert len(out.groups()) == 3
    assert ("jane doe", "two_people") in out.unclear()


def test_do_not_merge_pat_doublename(tmp_path):
    w = World()
    w.addr(a("pat.smith"), frm="Pat Doublename")
    w.addr(a("pat.jones"), frm="Pat Doublename")
    out = run_world(w, tmp_path)
    assert len(out.groups()) == 2
    assert out.unclear() == {("pat doublename", "two_people")}


def test_do_not_merge_same_email(tmp_path):
    w = World()
    w.addr(a("ann1"), frm="Ann Marsh")
    w.addr(a("ann2"), frm="Ann Marsh")
    w.mail(a("ann1"), to=[a("ann2")])
    out = run_world(w, tmp_path)
    assert len(out.groups()) == 2
    assert out.unclear() == {("ann marsh", "same_email")}
    w2 = World()
    w2.addr(a("ann1"), frm="Ann Marsh")
    w2.addr(a("ann2"), frm="Ann Marsh")
    assert run_world(w2, tmp_path / "b").joined(a("ann1"), a("ann2"))


def test_do_not_merge_chain(tmp_path):
    w = World()
    w.addr(a("ann.lee"))
    w.addr(a("anne.lee"))
    w.addr(a("bridge"), frm="Ann Lee", to="Anne Lee")
    out = run_world(w, tmp_path)
    assert len(out.groups()) == 3
    assert {r for _k, r in out.unclear()} == {"chain"}
    assert len(out.unclear()) == 2


def test_one_word_names_never_join(tmp_path):
    w = World()
    w.addr(a("sam1"), frm="Sam")
    w.addr(a("sam2"), frm="Sam")
    out = run_world(w, tmp_path)
    assert len(out.groups()) == 2
    assert out.unclear() == set()
    assert out.block("counts")["cells"]["one_word"]["value"] == 1


def test_no_nickname_table(tmp_path):
    w = World()
    w.addr(a("b1"), frm="Bob Smith")
    w.addr(a("b2"), frm="Robert Smith")
    w.addr(a("bob.smith"))
    w.addr(a("robert.smith"))
    out = run_world(w, tmp_path)
    assert out.joined(a("b1"), a("bob.smith"))
    assert out.joined(a("b2"), a("robert.smith"))
    assert not out.joined(a("b1"), a("b2"))
    assert len(out.groups()) == 2


def test_mislabelled_to_name_does_not_merge(tmp_path):
    w = World()
    w.addr(a("john.doe"), frm="John Doe", to="Jane Roe")
    w.addr(a("jane.roe"), frm="Jane Roe")
    w.addr(a("jroe"), frm="Jane Roe")
    out = run_world(w, tmp_path)
    assert not out.joined(a("john.doe"), a("jane.roe"))
    assert not out.joined(a("john.doe"), a("jroe"))


def test_codes_stable_key_dependent_and_anchor_stays(tmp_path):
    def build(extra):
        w = World()
        w.addr(a("john.doe"), frm="John Doe")
        w.addr(a("jd2"), frm="John Doe")
        if extra:
            w.addr(a("zz"), frm="John Doe")
        return w

    def codes_of(out):
        return set(out.persons.person_code)

    one = run_world(build(False), tmp_path / "1")
    two = run_world(build(False), tmp_path / "2")
    other = run_world(build(False), tmp_path / "3", key=OTHER_KEY)
    more = run_world(build(True), tmp_path / "4")
    assert codes_of(one) == codes_of(two)
    assert codes_of(one).isdisjoint(codes_of(other))
    assert codes_of(one) == codes_of(more)
    assert len(more.persons) == 3 and len(codes_of(more)) == 1


def test_no_code_collisions(tmp_path):
    w = World()
    for i in range(300):
        w.addr(a(f"person{letters(i)}"))
    out = run_world(w, tmp_path)
    assert out.persons.person_code.nunique() == 300


def net_world() -> World:
    w = World()
    for n in ("s", "r", "t", "u"):
        w.addr(a(n))
    w.mail(a("s"), to=[a("r")], cc=[a("r"), a("t"), a("s")])
    w.mail(a("s"), to=[a("u")], outside=2, mass=True)
    w.mail(a("s"))
    w.mail(a("s"), cc=[a("s")])
    return w


def test_network_rules(tmp_path):
    w = net_world()
    out = run_world(w, tmp_path)
    net, persons = out.table("network.parquet"), set(out.persons.person_code)
    assert set(net.sender_person) | set(net.recipient_person) <= persons
    assert (net.sender_person != net.recipient_person).all()
    first = net[net.email_id == 1]
    assert len(first) == 2
    to_row = first[
        first.recipient_person == out.persons.set_index("addr_code").person_code[w.code(a("r"))]
    ]
    assert to_row.kind.iloc[0] == "to"
    mixed = net[net.email_id == 2]
    assert len(mixed) == 1 and bool(mixed.is_mass.iloc[0]) and mixed.n_recipients.iloc[0] == 3
    assert set(net.email_id) == {1, 2}
    assert out.block("counts")["cells"]["self_links"]["value"] == 2


def test_email_senders_one_row_per_email(tmp_path):
    out = run_world(net_world(), tmp_path)
    senders = out.table("email_senders.parquet")
    assert list(senders.email_id) == [1, 2, 3, 4]
    assert senders.sender_person.nunique() == 1


def test_network_order_is_key_independent(tmp_path):
    w = net_world()
    one = run_world(w, tmp_path / "1").table("network.parquet")
    two = run_world(w, tmp_path / "2", key=OTHER_KEY).table("network.parquet")
    assert list(one.email_id) == list(two.email_id)
    assert list(one.kind) == list(two.kind)


def owner_world(prefix_extra=False) -> World:
    w = World()
    for n, name in (("john.doe", None), ("assistant", "Ann Helper"), ("kim.lee", None),
                    ("bob.ray", None), ("x.y", None)):  # fmt: skip
        w.addr(a(n), frm=name)
    for _ in range(6):
        w.mail(a("assistant"), to=[a("john.doe")], box="doe-j")
    w.mail(a("john.doe"), to=[a("assistant")], box="doe-j")
    for _ in range(6):
        w.mail(a("kim.lee"), box="zed-q")
    w.mail(a("x.y"), box="zed-q")
    w.mail(a("kim.lee"), to=[a("bob.ray")], box="tie-q")
    w.mail(a("bob.ray"), to=[a("kim.lee")], box="tie-q")
    return w


def test_owner_links(tmp_path):
    w = owner_world()
    out = run_world(w, tmp_path)
    links = out.table("owner_links.parquet", "private")
    persons = out.persons.set_index("addr_code").person_code
    by = {r.mailbox_code: (r.link_rule, r.person_code) for r in links.itertuples()}
    code = lambda box: __import__("enron_net.codes", fromlist=["x"]).mailbox_code(KEY, box)  # noqa: E731
    assert by[code("doe-j")] == ("name", persons[w.code(a("john.doe"))])
    assert by[code("zed-q")][0] == "activity"
    assert by[code("zed-q")][1] == persons[w.code(a("kim.lee"))]
    assert by[code("tie-q")][0] == "none" and pd.isna(by[code("tie-q")][1])
    owners = out.table("owners.parquet")
    assert set(owners.mailbox_code) == {code("doe-j"), code("zed-q")}
    assert out.block("owners")["total_row"][1]["value"] == 3


def test_owner_activity_needs_clear_lead(tmp_path):
    def build(top, second):
        w = World()
        for n in ("p", "r"):
            w.addr(a(n))
        for _ in range(top):
            w.mail(a("p"), box="zz-q")
        for _ in range(second):
            w.mail(a("r"), box="zz-q")
        return w

    clear = run_world(build(4, 1), tmp_path / "a")
    assert clear.table("owner_links.parquet", "private").link_rule.iloc[0] == "activity"
    close = run_world(build(3, 2), tmp_path / "b")
    assert close.table("owner_links.parquet", "private").link_rule.iloc[0] == "none"


def test_split_names():
    quoted = f'"Doe, John" <{a("jd")}>, "Roe, Jane" <{a("jr")}>'
    assert split_names(quoted) == ["Doe, John", "Roe, Jane"]
    assert split_names(f"Doe, John <{a('jd')}>") == ["Doe, John"]
    assert split_names(f"Doe, John <{exch('jd')}>, Roe, Jane <{exch('jr')}>") == [
        "Doe, John",
        "Roe, Jane",
    ]
    assert split_names(f"Bob Smith, Jane Doe <{a('jd')}>") == ["Bob Smith, Jane Doe"]
    assert split_names("John Doe, Jane Roe") == ["John Doe", "Jane Roe"]
    assert split_names(f"A <{a('x')}>, B") == ["A", "B"]
    assert split_names("") == []


def test_name_key_cuts_angle_part_and_titles():
    assert name_key(f'"Jane Doe" <{a("jane.doe")}>') == ("jane doe", "")
    assert name_key("Jane Doe, VP") == ("jane doe", "")


def test_outside_sender_same_key_is_blocked(tmp_path):
    w = World()
    w.addr(a("ann1"), frm="Ann Marsh")
    w.addr(a("ann2"), frm="Ann Marsh")
    w.mail(None, to=[a("ann1"), a("ann2")], outside=0)
    out = run_world(w, tmp_path)
    assert len(out.groups()) == 2
    assert out.unclear() == {("ann marsh", "same_email")}


def test_owner_name_needs_activity_floor(tmp_path):
    w = World()
    w.addr(a("john.doe"))
    w.addr(a("other.pal"))
    w.mail(a("john.doe"), box="doe-j")
    for _ in range(9):
        w.mail(a("other.pal"), box="doe-j")
    out = run_world(w, tmp_path)
    link = out.table("owner_links.parquet", "private").iloc[0]
    assert link.link_rule == "activity"


def xto_world(active_fillers: int, inactive: int) -> World:
    w = World()
    w.addr(a("sink"))
    w.addr(a("pp"))
    w.addr(a("qq.nn"))

    def deliver(norm, name, n):
        for _ in range(n):
            w.mail(a("sink"), to=[norm], x_to=name)

    deliver(a("pp"), "Qq Nn", 10)
    deliver(a("qq.nn"), "Qq Nn", 10)
    for i in range(active_fillers + inactive):
        first, last = letters(i), letters(i + 500)
        norm = a(f"{first}.{last}")
        w.addr(norm)
        deliver(norm, f"{first.title()} {last.title()}", 10 if i < active_fillers else 1)
    return w


def xfigures(out):
    cells = out.block("xto")["cells"]
    return {k: v["value"] for k, v in cells.items()}, out.block("xto")["labels"]["verdict"]


@pytest.mark.parametrize(
    ("active", "inactive", "verdict"),
    [(37, 61, "keep"), (38, 60, "drop"), (37, 51, "drop")],
)
def test_xto_thresholds(tmp_path, active, inactive, verdict):
    out = run_world(xto_world(active, inactive), tmp_path)
    figures, got = xfigures(out)
    assert figures["active"] == active + 3
    assert figures["extra"] == 2
    assert got == verdict
    if (active, inactive) == (37, 61):
        assert figures["checkable"] == 100 and figures["conflicts"] == 1
        assert figures["gain"] == 0.05 and figures["conflict_share"] == 0.01
    assert out.joined(a("pp"), a("qq.nn")) == (verdict == "keep")


def test_xto_drop_equals_run_without(tmp_path):
    w = xto_world(38, 60)
    test = run_world(w, tmp_path / "t", mode="test")
    drop = run_world(w, tmp_path / "d", mode="drop")
    names = (
        "persons.parquet", "network.parquet", "owners.parquet", "email_senders.parquet",
        "owner_links.parquet", "unclear.parquet",
    )  # fmt: skip
    for name in names:
        zone = (
            "work"
            if name in ("network.parquet", "owners.parquet", "email_senders.parquet")
            else "private"
        )
        assert test.table(name, zone).equals(drop.table(name, zone))


def test_xto_count_mismatch_gives_no_pair(tmp_path):
    w = World()
    w.addr(a("sink"))
    w.addr(a("pp"))
    w.addr(a("qq.nn"))
    for _ in range(12):
        w.mail(a("sink"), to=[a("pp"), a("qq.nn")], x_to="Qq Nn")
    out = run_world(w, tmp_path)
    assert xfigures(out)[0]["pairings"] == 0
    assert not out.joined(a("pp"), a("qq.nn"))


def test_xto_split_pairs_doe_john_form(tmp_path):
    w = World()
    w.addr(a("sink"))
    w.addr(a("john.doe"))
    for _ in range(10):
        w.mail(a("sink"), to=[a("john.doe")], x_to=f"Doe, John <{a('jd', 'other.org')}>")
    figures, _ = xfigures(run_world(w, tmp_path))
    assert figures["pairings"] == 1 and figures["checkable"] == 1 and figures["conflicts"] == 0


def test_xto_exchange_style_list_pairs_each_entry(tmp_path):
    w = World()
    w.addr(a("sink"))
    w.addr(a("john.doe"))
    w.addr(a("jane.roe"))
    for _ in range(10):
        w.mail(
            a("sink"),
            to=[a("john.doe"), a("jane.roe")],
            x_to=f"Doe, John <{exch('JD')}>, Roe, Jane <{exch('JR')}>",
        )
    figures, _ = xfigures(run_world(w, tmp_path))
    assert figures["pairings"] == 2 and figures["checkable"] == 2 and figures["conflicts"] == 0


def test_xto_pairs_with_outside_are_dropped(tmp_path):
    w = World()
    w.addr(a("sink"))
    w.addr(a("john.doe"))
    for _ in range(10):
        w.mail(a("sink"), to=[a("john.doe")], outside=1, x_to="John Doe, Outside Person")
    figures, _ = xfigures(run_world(w, tmp_path))
    assert figures["pairings"] == 1


def test_report_identical_across_runs_and_keys_without_names(tmp_path):
    w = scenario()
    one = run_world(w, tmp_path / "1")
    two = run_world(w, tmp_path / "2", key=OTHER_KEY)
    assert dump(one.report) == dump(two.report)
    text = (one.work / "report" / "identity.json").read_text()
    assert json.loads(text)["title"] == "Identity"
    for word in ("kowalski", "doublename", "kazimir", "sam1", "enron", "lone"):
        assert word not in text.lower()


def test_private_outputs_stay_in_private_zone(tmp_path):
    out = run_world(scenario(), tmp_path)
    for name in ("persons.parquet", "owner_links.parquet", "unclear.parquet"):
        assert (out.private / name).exists() and not (out.work / name).exists()


def test_group_sizes_table_has_buckets_and_persons_total(tmp_path):
    out = run_world(scenario(), tmp_path)
    table = out.block("group_sizes")
    assert [r[0] for r in table["rows"]] == ["1", "2", "3-5", "6+"]
    assert table["total_row"][1]["value"] == len(out.groups())
    assert sum(r[1]["value"] for r in table["rows"]) == len(out.groups())


def test_fixture_matches_expected_report(tmp_path):
    out = run_world(world_from_maildir(), tmp_path)
    exp = json.loads((EXPECTED / "identity.json").read_text())
    counts = out.block("counts")["cells"]
    joins = {r[0]: r[1]["value"] for r in out.block("joins")["rows"] if r[1]["value"]}
    assert counts["inside"]["value"] == exp["inside_addresses"]
    assert counts["persons"]["value"] == exp["persons"]
    assert joins == exp["joins_by_rule"]
    assert out.block("unclear")["total_row"][1]["value"] == exp["unclear_names"]
    assert counts["one_word"]["value"] == exp["one_word_names_not_joined"]


def test_run_requires_known_senders(tmp_path):
    w = World()
    w.addr(a("s"))
    w.mail(a("s"))
    private, work = w.write(tmp_path)
    import pyarrow.parquet as pq

    table = pq.read_table(private / "lookup.parquet").slice(0, 0)
    pq.write_table(table, private / "lookup.parquet")
    with pytest.raises((ValueError, KeyError)):
        identity.run(key=KEY, private=private, work=work, mode="drop")


def cli(stage, env):
    return subprocess.run(
        [sys.executable, "-m", "enron_net", stage],
        cwd=ROOT, env=env, capture_output=True, text=True,
    )  # fmt: skip


def test_cli_identity_after_ingest_and_clean(tmp_path, fixture_archive, throwaway_key):
    env = {
        **os.environ,
        "DATA_DIR": str(tmp_path / "data"),
        "RAW": str(fixture_archive),
        "ENRON_KEY_FILE": str(throwaway_key),
    }
    for stage in ("ingest", "clean", "identity"):
        proc = cli(stage, env)
        assert proc.returncode == 0, proc.stderr
    work, private = tmp_path / "data" / "work", tmp_path / "data" / "private"
    report = json.loads((work / "report" / "identity.json").read_text())
    assert report["title"] == "Identity"
    for name in ("owners", "email_senders", "network"):
        assert (work / f"{name}.parquet").exists()
    for name in ("persons", "owner_links", "unclear"):
        assert (private / f"{name}.parquet").exists() and not (work / f"{name}.parquet").exists()
    assert "@" not in proc.stdout + proc.stderr


def test_cli_identity_without_input_prints_error_class_only(tmp_path, throwaway_key):
    env = {**os.environ, "DATA_DIR": str(tmp_path / "data"), "ENRON_KEY_FILE": str(throwaway_key)}
    proc = cli("identity", env)
    assert proc.returncode == 1
    assert re.fullmatch(r"identity: failed \(\w+\)", proc.stderr.strip())
    assert str(tmp_path) not in proc.stderr


def test_default_mode_is_drop(tmp_path):
    w = xto_world(38, 60)
    private, work = w.write(tmp_path / "d", KEY)
    report = identity.run(key=KEY, private=private, work=work)
    assert report["params"]["xnames"] == "drop"
    assert report["params"]["xnames"] == config.XNAMES
