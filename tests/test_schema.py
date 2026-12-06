import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from enron_net import leakscan, schema

WORK_FILES = [f for f in schema.FILES if f.zone == schema.WORK]
PRIVATE_FILES = [f for f in schema.FILES if f.zone == schema.PRIVATE]


def test_every_file_has_a_known_zone_and_columns():
    assert len({f.name for f in schema.FILES}) == len(schema.FILES)
    for f in schema.FILES:
        assert f.zone in schema.ZONES
        assert f.columns


def test_contract_has_the_final_files():
    assert {f.name for f in schema.FILES} == {
        "lookup.parquet", "mailboxes.parquet", "xnames.parquet", "persons.parquet",
        "owner_links.parquet", "unclear.parquet",
        "messages.parquet", "recipients.parquet", "emails.parquet", "email_recipients.parquet",
        "email_mailboxes.parquet", "outside_monthly.parquet", "owners.parquet",
        "email_senders.parquet", "network.parquet",
    }  # fmt: skip
    assert schema.REPORT_JSON_STEPS == ("ingest", "clean", "identity", "analyze", "risk")


def test_work_zone_has_no_raw_dates_or_offsets():
    columns = set().union(*(f.column_names for f in WORK_FILES))
    assert "date_raw" not in columns
    assert "date_utc" in columns and "date_status" in columns


def test_owner_link_split_keeps_person_code_private():
    assert "person_code" in schema.PRIVATE_ONLY_COLUMNS
    assert schema.BY_NAME["owners.parquet"].zone == schema.WORK
    assert schema.BY_NAME["owner_links.parquet"].zone == schema.PRIVATE


def test_private_only_columns_are_not_allowed_in_public_zones():
    expected = {"address_norm", "display_name", "raw_value", "mailbox_path", "name_key"}
    assert expected <= schema.PRIVATE_ONLY_COLUMNS
    assert not schema.PRIVATE_ONLY_COLUMNS & schema.PUBLIC_COLUMNS
    for f in WORK_FILES:
        assert not f.column_names & schema.PRIVATE_ONLY_COLUMNS


def test_allowed_columns_per_file():
    assert schema.allowed_columns("emails.parquet") == schema.BY_NAME["emails.parquet"].column_names
    assert schema.allowed_columns("lookup.parquet") == schema.PUBLIC_COLUMNS
    assert schema.allowed_columns("unknown.parquet") == schema.PUBLIC_COLUMNS


def write_empty(path, spec):
    pq.write_table(pa.table({c: pa.array([], pa.string()) for c in spec.column_names}), path)


@pytest.mark.parametrize("spec", WORK_FILES, ids=lambda s: s.name)
def test_every_work_file_passes_the_scanner_column_check(tmp_path, spec):
    path = tmp_path / spec.name
    write_empty(path, spec)
    findings = leakscan.scan_file(path, None, {})
    assert [f for f in findings if f.reason == "column not on allow list"] == []


@pytest.mark.parametrize("spec", PRIVATE_FILES, ids=lambda s: s.name)
def test_private_files_in_a_public_zone_are_flagged(tmp_path, spec):
    path = tmp_path / spec.name
    write_empty(path, spec)
    flagged = {f.sample for f in leakscan.scan_file(path, None, {})}
    assert flagged == set(spec.column_names - schema.PUBLIC_COLUMNS)


def test_outside_monthly_has_mailbox_count():
    assert "n_mailboxes" in schema.BY_NAME["outside_monthly.parquet"].column_names
