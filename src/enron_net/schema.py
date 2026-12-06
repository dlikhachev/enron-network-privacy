from dataclasses import dataclass

RAW, PRIVATE, WORK, REPORTS = "raw", "private", "work", "reports"
ZONES = (RAW, PRIVATE, WORK, REPORTS)

REPORT_JSON_STEPS = ("ingest", "clean", "identity", "analyze", "risk")


@dataclass(frozen=True)
class FileSpec:
    name: str
    zone: str
    columns: tuple[tuple[str, str], ...]

    @property
    def column_names(self) -> frozenset[str]:
        return frozenset(c for c, _ in self.columns)


def _f(name, zone, **cols):
    return FileSpec(name, zone, tuple(cols.items()))


# Types: code = 16-hex string, month = "YYYY-MM", ts = whole seconds, written as
# timestamp[ms, UTC] with zero millis.
FILES: tuple[FileSpec, ...] = (
    _f(
        "lookup.parquet", PRIVATE,
        addr_code="code", address_norm="str", addr_kind="str", display_name="str",
        source_field="str", n_seen="int",
    ),
    _f("mailboxes.parquet", PRIVATE, mailbox_path="str", mailbox_code="code"),
    _f("xnames.parquet", PRIVATE, msg_id="int", field="str", raw_value="str"),
    _f(
        "persons.parquet", PRIVATE,
        addr_code="code", person_code="code", join_rule="str", group_size="int",
    ),
    _f("owner_links.parquet", PRIVATE, mailbox_code="code", person_code="code", link_rule="str"),
    _f("unclear.parquet", PRIVATE, name_key="str", n_addresses="int", reason="str"),
    _f(
        "messages.parquet", WORK,
        msg_id="int", mailbox_code="code", date_utc="ts", date_status="str",
        sender_addr_code="code", sender_org_code="code", sender_is_inside="bool",
        sender_valid="bool",
    ),
    _f(
        "recipients.parquet", WORK,
        msg_id="int", kind="str", position="int", addr_code="code", org_code="code",
        is_inside="bool", addr_valid="bool",
    ),
    _f(
        "emails.parquet", WORK,
        email_id="int", date_utc="ts", sender_addr_code="code", category="str",
        n_recipients="int", is_mass="bool",
    ),
    _f("email_recipients.parquet", WORK, email_id="int", kind="str", addr_code="code"),
    _f("email_mailboxes.parquet", WORK, email_id="int", mailbox_code="code"),
    _f(
        "outside_monthly.parquet", WORK,
        month="str", emails_out="int", emails_in="int", emails_mixed="int",
        outside_only="int", n_outside_orgs="int", n_mailboxes="int",
    ),
    _f("owners.parquet", WORK, mailbox_code="code", owner_person="code"),
    _f("email_senders.parquet", WORK, email_id="int", sender_person="code"),
    _f(
        "network.parquet", WORK,
        email_id="int", date_utc="ts", sender_person="code", recipient_person="code",
        kind="str", n_recipients="int", is_mass="bool",
    ),
)  # fmt: skip

BY_NAME = {f.name: f for f in FILES}

PUBLIC_COLUMNS: frozenset[str] = frozenset(
    c for f in FILES if f.zone in (WORK, REPORTS) for c in f.column_names
)
PRIVATE_ONLY_COLUMNS: frozenset[str] = (
    frozenset(c for f in FILES if f.zone == PRIVATE for c in f.column_names) - PUBLIC_COLUMNS
)


def allowed_columns(file_name: str) -> frozenset[str]:
    spec = BY_NAME.get(file_name)
    if spec is not None and spec.zone in (WORK, REPORTS):
        return spec.column_names
    return PUBLIC_COLUMNS
