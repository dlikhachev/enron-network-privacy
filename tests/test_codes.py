import os
import re

from enron_net import codes


def test_shape_is_16_hex():
    key = b"k" * 32
    for fn in (codes.addr_code, codes.mailbox_code, codes.person_code, codes.org_code):
        assert re.fullmatch(r"[0-9a-f]{16}", fn(key, "value"))


def test_same_key_same_code():
    key = os.urandom(32)
    assert codes.addr_code(key, "a") == codes.addr_code(key, "a")


def test_normalizes_case_and_space():
    key = b"k" * 32
    assert codes.addr_code(key, " A ") == codes.addr_code(key, "a")


def test_other_key_other_code():
    assert codes.addr_code(b"a" * 32, "x") != codes.addr_code(b"b" * 32, "x")


def test_prefixes_separate_code_types():
    key = b"k" * 32
    values = {
        fn(key, "same")
        for fn in (codes.addr_code, codes.mailbox_code, codes.person_code, codes.org_code)
    }
    assert len(values) == 4


def test_prefixes_are_the_planned_ones():
    assert (codes.ADDR, codes.MAILBOX, codes.PERSON, codes.ORG) == (
        "addr:",
        "mbx:",
        "person:",
        "org:",
    )


def test_matches_reference_hmac():
    import hashlib
    import hmac

    key = b"k" * 32
    expected = hmac.new(key, b"addr:x", hashlib.sha256).hexdigest()[:16]
    assert codes.addr_code(key, "x") == expected


def test_no_collisions_in_100k_values():
    key = b"k" * 32
    made = {codes.addr_code(key, f"user{i}@enron.com") for i in range(100_000)}
    assert len(made) == 100_000
