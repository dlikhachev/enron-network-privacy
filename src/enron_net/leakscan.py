import codecs
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.compute as _pc
import pyarrow.parquet as pq

from . import config, schema

pc: Any = _pc

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@(?:[A-Za-z0-9\-]+\.)+[A-Za-z]{2,}")
EXCHANGE_RE = re.compile(
    r"/o=\w|/ou=\w|cn=recipients|imceanotes-|/[a-z]+@[a-z]{2,}\b(?!\.)|\w@(?:ect|enron)\b(?!\.)",
    re.IGNORECASE,
)
WORD_RE = re.compile(r"[a-z0-9]+")
FOLDER_RE = re.compile(r"[a-z0-9][a-z0-9_.\-]*")
FOLDER_STRIP = ".-_"
MAX_NAME_WORDS = 4
DEFAULT_PATHS = ("data/work", "deliverables", "README.md")
MARKER_ALLOWED_DIRS = ("src/", "tests/")


@dataclass(frozen=True)
class Finding:
    file: str
    reason: str
    sample: str

    def __str__(self) -> str:
        return f"{self.file}: {self.reason}: {mask(self.sample)}"


def mask(value: str) -> str:
    return value[:3] + "***"


@dataclass
class Lookup:
    addresses: frozenset[str]
    name_keys: frozenset[tuple[str, ...]]
    folders: frozenset[str]


def name_key(name: str) -> tuple[str, ...] | None:
    words = [w for w in WORD_RE.findall(name.lower()) if len(w) > 1]
    if len(words) < 2:
        return None
    return tuple(sorted(words))


def load_lookup(private_dir: Path) -> Lookup | None:
    lookup_file = private_dir / "lookup.parquet"
    if not lookup_file.exists():
        return None
    table = pq.read_table(lookup_file)
    addresses, keys, folders = set(), set(), set()
    if "address_norm" in table.column_names:
        addresses = {a.lower() for a in table["address_norm"].to_pylist() if a}
    if "display_name" in table.column_names:
        for name in table["display_name"].to_pylist():
            key = name_key(name or "")
            if key:
                keys.add(key)
    mailbox_file = private_dir / "mailboxes.parquet"
    if mailbox_file.exists():
        for path in pq.read_table(mailbox_file)["mailbox_path"].to_pylist():
            if path:
                folders.add(path.strip("/").split("/")[-1].lower())
    unclear_file = private_dir / "unclear.parquet"
    if unclear_file.exists():
        for value in pq.read_table(unclear_file)["name_key"].to_pylist():
            key = name_key(value or "")
            if key:
                keys.add(key)
    return Lookup(frozenset(addresses), frozenset(keys), frozenset(folders))


def load_allowlist(path: Path | None = None) -> dict[str, tuple[str, ...]]:
    """Exact strings, optionally limited to path prefixes: `string | src/ tests/ # reason`."""
    path = path or Path(os.environ.get("LEAK_ALLOWLIST", "leak_allowlist.txt"))
    if not path.exists():
        return {}
    entries: dict[str, tuple[str, ...]] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        body = line.split(" #", 1)[0].strip()
        if not body or body.startswith("#"):
            continue
        entry, _, scope = body.partition(" | ")
        entries[entry.strip().lower()] = tuple(scope.split())
    return entries


def _relative(path: Path) -> str:
    try:
        return Path(os.path.relpath(path)).as_posix()
    except ValueError:
        return Path(path).as_posix()


def _is_allowed(rel: str, reason: str, sample: str, allow: dict[str, tuple[str, ...]]) -> bool:
    scopes = allow.get(sample.lower())
    if scopes is None:
        return False
    if reason == "marker word" and not rel.startswith(MARKER_ALLOWED_DIRS):
        return False
    return not scopes or rel.startswith(scopes)


def scan_text(text: str, lookup: Lookup | None) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    for marker in config.MARKERS:
        if marker in text:
            found.append(("marker word", marker))
    for m in EMAIL_RE.finditer(text):
        value = m.group(0)
        if lookup and value.lower() in lookup.addresses:
            found.append(("address from private lookup", value))
        else:
            found.append(("email address", value))
    for m in EXCHANGE_RE.finditer(text):
        found.append(("Exchange/Lotus address form", _token_around(text, m)))
    if lookup:
        found.extend(_scan_lookup(text, lookup))
    return found


def _token_around(text: str, match: re.Match) -> str:
    start, end = match.span()
    while start > 0 and not text[start - 1].isspace():
        start -= 1
    while end < len(text) and not text[end].isspace():
        end += 1
    return text[start:end].strip("`'\"()[]<>,;:.")


def _scan_lookup(text: str, lookup: Lookup) -> list[tuple[str, str]]:
    found = []
    lowered = text.lower()
    if lookup.folders:
        for token in {t.strip(FOLDER_STRIP) for t in FOLDER_RE.findall(lowered)}:
            if token in lookup.folders:
                found.append(("mailbox folder name from private lookup", token))
    if lookup.name_keys:
        for line in lowered.splitlines():
            words = [w for w in WORD_RE.findall(line) if len(w) > 1]
            for i in range(len(words)):
                for n in range(2, MAX_NAME_WORDS + 1):
                    window = words[i : i + n]
                    if len(window) == n and tuple(sorted(window)) in lookup.name_keys:
                        found.append(("name from private lookup", " ".join(window)))
    return found


def _scan_parquet(path: Path, lookup) -> list[tuple[str, str]]:
    found = []
    allowed = schema.allowed_columns(path.name)
    table = pq.read_table(path)
    for col in table.column_names:
        if col not in allowed:
            found.append(("column not on allow list", col))
    for col in table.column_names:
        column = table[col]
        if isinstance(column, pa.ChunkedArray):
            column = column.combine_chunks()
        values = _string_values(column, col, found)
        found.extend(scan_text("\n".join(values), lookup))
    return found


def _string_values(array, name: str, found: list[tuple[str, str]]) -> list[str]:
    kind = array.type
    if pa.types.is_dictionary(kind):
        return _string_values(array.cast(kind.value_type), name, found)
    if pa.types.is_string(kind) or pa.types.is_large_string(kind):
        return [v for v in pc.unique(array).to_pylist() if v]
    if pa.types.is_list(kind) or pa.types.is_large_list(kind) or pa.types.is_fixed_size_list(kind):
        return _string_values(pc.list_flatten(array), name, found)
    if pa.types.is_struct(kind):
        values: list[str] = []
        for i in range(kind.num_fields):
            values += _string_values(pc.struct_field(array, i), name, found)
        return values
    if pa.types.is_binary(kind) or pa.types.is_large_binary(kind) or pa.types.is_map(kind):
        found.append(("binary or map column", name))
    return []


def _read_pdf(path: Path) -> str:
    from pypdf import PdfReader

    return "\n".join(page.extract_text() or "" for page in PdfReader(path).pages)


def scan_file(
    path: Path, lookup: Lookup | None, allow: dict[str, tuple[str, ...]]
) -> list[Finding]:
    suffix = path.suffix.lower()
    if suffix == ".parquet":
        raw = _scan_parquet(path, lookup)
    elif suffix == ".pdf":
        raw = scan_text(_read_pdf(path), lookup)
    else:
        data = path.read_bytes()
        if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
            text = data.decode("utf-16", errors="replace")
        elif b"\0" in data[:8192]:
            print(f"leakscan: skipped binary file: {path}", file=sys.stderr)
            return []
        else:
            text = data.decode("utf-8", errors="replace")
        raw = scan_text(text, lookup)
    rel = _relative(path)
    seen = dict.fromkeys(item for item in raw if not _is_allowed(rel, *item, allow))
    return [Finding(str(path), reason, sample) for reason, sample in seen]


def iter_files(paths) -> list[Path]:
    files: list[Path] = []
    for p in map(Path, paths):
        if p.is_dir():
            files.extend(sorted(f for f in p.rglob("*") if f.is_file()))
        elif p.is_file():
            files.append(p)
    return files


def scan_paths(paths, private_dir: Path | None = None) -> tuple[list[Finding], bool]:
    lookup = load_lookup(private_dir or config.private_dir())
    allow = load_allowlist()
    findings = []
    for f in iter_files(paths):
        findings.extend(scan_file(f, lookup, allow))
    return findings, lookup is not None


def run(paths=None) -> int:
    findings, full = scan_paths(paths or DEFAULT_PATHS)
    if not full:
        print("leakscan: reduced scan (private lookup not found)", file=sys.stderr)
    for finding in findings:
        print(finding)
    if findings:
        print(f"leakscan: FAILED, {len(findings)} finding(s)", file=sys.stderr)
        return 1
    print("leakscan: ok")
    return 0
