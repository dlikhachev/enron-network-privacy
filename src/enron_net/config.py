import os
import re
from pathlib import Path
from typing import NamedTuple

ARCHIVE_NAME = "enron_mail_20150507.tar.gz"

INSIDE_DOMAINS = ("enron.com", "enron.net", "enron.co.uk")
LOTUS_DOMAINS = ("ect", "enron")
EXCHANGE_INSIDE_PREFIX = "/o=enron"
YEAR_MIN = 1998
YEAR_MAX = 2002
MIN_PEOPLE = 10
MASS_THRESHOLDS = (20, 50, 100, 200)
SEED = 20010301
MARKERS = ("BODY-SENTINEL", "SUBJECT-SENTINEL")

XNAMES = "drop"
MAX_HEADER_BYTES = 65536
KNOWN_FIELDS = (
    "message-id", "date", "from", "to", "subject", "cc", "bcc", "mime-version",
    "content-type", "content-transfer-encoding", "x-from", "x-to", "x-cc", "x-bcc",
    "x-folder", "x-origin", "x-filename",
)  # fmt: skip
MASS_THRESHOLD_OVERRIDE = None
MIN_SENT = 10
MIN_EMAILS_MONTH = 10
BOOTSTRAP_B = 500
EVENTS = (
    ("2001-08", "CEO resigns"),
    ("2001-10", "loss reported"),
    ("2001-12", "bankruptcy"),
)
CHART_LABELS = {
    "month": "Month",
    "colleagues_avg": "Colleagues per person (average)",
    "people": "People",
    **{f"event_{month}": label for month, label in EVENTS},
}


def data_dir() -> Path:
    return Path(os.environ.get("DATA_DIR", "data"))


def raw_path() -> Path:
    return Path(os.environ.get("RAW", str(data_dir() / "raw" / ARCHIVE_NAME)))


def key_path() -> Path:
    default = Path.home() / ".config" / "enron_net" / "hmac.key"
    return Path(os.environ.get("ENRON_KEY_FILE", str(default)))


def private_dir() -> Path:
    return data_dir() / "private"


def work_dir() -> Path:
    return data_dir() / "work"


def reports_dir() -> Path:
    return Path(os.environ.get("REPORTS_DIR", "deliverables"))


class AddressClass(NamedTuple):
    kind: str
    status: str
    domain: str | None


def _edit_distance_at_most_one(a: str, b: str) -> bool:
    if a == b:
        return True
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b, strict=True)) == 1
    short, long = sorted((a, b), key=len)
    return any(long[:i] + long[i + 1 :] == short for i in range(len(long)))


def is_inside_domain(domain: str) -> bool:
    domain = domain.lower().strip(".")
    return any(domain == d or domain.endswith("." + d) for d in INSIDE_DOMAINS)


def is_typo_domain(domain: str) -> bool:
    domain = domain.lower().strip(".")
    if is_inside_domain(domain):
        return False
    labels = domain.split(".")
    for d in INSIDE_DOMAINS:
        n = len(d.split("."))
        if len(labels) >= n and _edit_distance_at_most_one(".".join(labels[-n:]), d):
            return True
    return False


IMCEA_PREFIX = "imceanotes-"
ESCAPE_RE = re.compile(r"\+([0-9a-f]{2})")


def _decode_escapes(text: str) -> str:
    return ESCAPE_RE.sub(lambda m: chr(int(m.group(1), 16)), text)


def classify_address(raw: str) -> AddressClass:
    """Exchange first, then Lotus, then SMTP. status is inside, outside or bad."""
    value = raw.strip().strip("<>").strip().lower()
    if value.startswith("/o="):
        if value.startswith(EXCHANGE_INSIDE_PREFIX + "/"):
            return AddressClass("exchange", "inside", None)
        return AddressClass("exchange", "bad", None)
    if "@" not in value:
        parts = value.split("/")
        if len(parts) >= 2 and parts[-1] in LOTUS_DOMAINS:
            return AddressClass("lotus", "inside", None)
        return AddressClass("smtp", "bad", None)
    local, _, domain = value.rpartition("@")
    domain = domain.strip(".")
    if not local or not domain:
        return AddressClass("smtp", "bad", None)
    if "." not in domain:
        if domain in LOTUS_DOMAINS:
            return AddressClass("lotus", "inside", None)
        return AddressClass("smtp", "bad", None)
    if local.startswith(IMCEA_PREFIX) and is_inside_domain(domain):
        return _classify_imcea(local[len(IMCEA_PREFIX) :])
    if is_inside_domain(domain):
        return AddressClass("smtp", "inside", domain)
    if is_typo_domain(domain):
        return AddressClass("smtp", "bad", domain)
    return AddressClass("smtp", "outside", domain)


def _classify_imcea(encoded: str) -> AddressClass:
    inner = _decode_escapes(encoded).strip()
    if not inner:
        return AddressClass("lotus", "bad", None)
    got = classify_address(inner)
    if got.kind == "lotus":
        return got
    if "@" not in inner:
        return AddressClass("lotus", "bad", None)
    return AddressClass("lotus", got.status, got.domain)
