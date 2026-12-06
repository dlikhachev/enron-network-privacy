import pytest

from enron_net import config
from helpers import at


def c(value):
    return config.classify_address(value)


@pytest.mark.parametrize(
    "address",
    [
        at("a.b", "enron.com"),
        at("a.b", "ENRON.COM"),
        at("a.b", "ect.enron.com"),
        at("a.b", "x.y.enron.com"),
        at("a.b", "enron.net"),
        at("a.b", "corp.enron.net"),
        at("a.b", "enron.co.uk"),
        at("a.b", "uk.enron.co.uk"),
        "<" + at("a.b", "enron.com") + ">",
    ],
)
def test_smtp_inside(address):
    got = c(address)
    assert (got.kind, got.status) == ("smtp", "inside")


@pytest.mark.parametrize(
    "address",
    ["/O=ENRON/OU=NA/CN=RECIPIENTS/CN=ABC", "/o=enron/ou=eu/cn=recipients/cn=x"],
)
def test_exchange_inside(address):
    got = c(address)
    assert (got.kind, got.status) == ("exchange", "inside")


def test_exchange_of_other_company_is_bad():
    for value in ("/O=OTHERCO/OU=NA/CN=X", "/O=ENRONFAKE/OU=NA/CN=X"):
        got = c(value)
        assert (got.kind, got.status) == ("exchange", "bad")


@pytest.mark.parametrize(
    "local",
    [
        "IMCEANOTES-Uma+20Fakeuser+40ENRON",
        "IMCEANOTES-Uma+20Fakeuser+40ECT",
        "IMCEANOTES-Jeff+20Doe+2FHOU+2FECT",
        "imceanotes-uma+20fakeuser+40enron",
    ],
)
def test_imceanotes_with_lotus_inner_is_inside_lotus(local):
    got = c(at(local, "ENRON.com"))
    assert (got.kind, got.status) == ("lotus", "inside")


def test_imceanotes_with_inner_smtp_classifies_the_inner_address():
    inside = c(at("IMCEANOTES-Bob+40enron.com", "enron.com"))
    assert (inside.kind, inside.status, inside.domain) == ("lotus", "inside", "enron.com")
    outside = c(at("IMCEANOTES-Bob+40example.com", "enron.com"))
    assert (outside.kind, outside.status, outside.domain) == ("lotus", "outside", "example.com")
    typo = c(at("IMCEANOTES-Bob+40enron.colm", "enron.com"))
    assert (typo.kind, typo.status) == ("lotus", "bad")


@pytest.mark.parametrize("local", ["IMCEANOTES-", "IMCEANOTES-junk", "IMCEANOTES-+20"])
def test_imceanotes_without_usable_inner_is_bad(local):
    assert c(at(local, "enron.com")).status == "bad"


def test_imceanotes_at_an_outside_domain_is_plain_smtp():
    got = c(at("IMCEANOTES-Bob+20X", "example.com"))
    assert (got.kind, got.status) == ("smtp", "outside")


@pytest.mark.parametrize(
    "address",
    [
        "Jeff.Doe/HOU/ECT@ECT",
        "jeff.doe/hou/ect@enron",
        "Jeff Doe/HOU/ECT",
        "someone@ect",
        "someone@ENRON",
    ],
)
def test_lotus_inside(address):
    got = c(address)
    assert (got.kind, got.status) == ("lotus", "inside")


@pytest.mark.parametrize(
    "domain",
    [
        "enron.colm",
        "enron.cm",
        "enron.co",
        "renron.com",
        "enrn.com",
        "enron.nett",
        "eenron.com",
        "ect.enron.colm",
    ],
)
def test_typo_domains_are_bad(domain):
    got = c(at("x", domain))
    assert got.status == "bad"


@pytest.mark.parametrize(
    "domain", ["example.com", "enrononline.com", "notenron.com", "partner1.example.com"]
)
def test_other_domains_are_outside_orgs(domain):
    got = c(at("x", domain))
    assert (got.status, got.domain) == ("outside", domain)


@pytest.mark.parametrize("value", ["", "plain", "@enron.com", "x@", "x@localhost", "x@@"])
def test_garbage_is_bad(value):
    assert c(value).status == "bad"


def test_label_boundaries_not_substrings():
    assert c(at("x", "fakeenron.com")).status != "inside"
    assert not config.is_inside_domain("enron.com.evil.test")
    assert config.is_inside_domain("a.enron.com")


def test_inside_domains_pinned():
    assert config.INSIDE_DOMAINS == ("enron.com", "enron.net", "enron.co.uk")


def test_pinned_settings():
    assert config.XNAMES == "drop"
    assert config.MAX_HEADER_BYTES == 65536
    assert config.MASS_THRESHOLD_OVERRIDE is None
    assert (config.MIN_SENT, config.MIN_EMAILS_MONTH) == (10, 10)
    assert config.BOOTSTRAP_B == 500
    assert not hasattr(config, "ROTATIONS")
    assert config.EVENTS == (
        ("2001-08", "CEO resigns"),
        ("2001-10", "loss reported"),
        ("2001-12", "bankruptcy"),
    )


def test_known_fields_are_lowercase_standard_names():
    assert {"date", "from", "to", "cc", "subject", "message-id", "x-from", "x-filename"} <= set(
        config.KNOWN_FIELDS
    )
    assert all(f == f.lower() for f in config.KNOWN_FIELDS)
    assert "bcc" in config.KNOWN_FIELDS


def test_chart_labels_include_events_and_are_plain_text():
    for month, label in config.EVENTS:
        assert config.CHART_LABELS[f"event_{month}"] == label
    assert {"colleagues_avg", "people", "month"} <= set(config.CHART_LABELS)
    assert "placebo" not in config.CHART_LABELS and "centralization" not in config.CHART_LABELS
    for label in config.CHART_LABELS.values():
        assert "@" not in label and "/" not in label
