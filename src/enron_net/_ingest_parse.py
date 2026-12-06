import datetime as dt
import re
from typing import NamedTuple

DUP_FIELDS = ("from", "to", "cc", "date")
COMMENT_RE = re.compile(r"\([^()]*\)")
NAME_QUOTES = " \t\"'"


class Header(NamedTuple):
    fields: dict[str, str]
    duplicates: int
    skipped: int
    latin1: bool
    capped: bool


def read_header(data: bytes, cap: int) -> Header:
    over = len(data) > cap
    lines = data[:cap].split(b"\n") if over else data.split(b"\n")
    if over:
        lines.pop()
    block = []
    blank = False
    for line in lines:
        if line.endswith(b"\r"):
            line = line[:-1]
        if not line:
            blank = True
            break
        block.append(line)
    capped = over and not blank
    raw = b"\n".join(block)
    try:
        text = raw.decode("utf-8")
        latin1 = False
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
        latin1 = True
    entries: list[list[str]] = []
    skipped = 0
    open_entry = False
    for line in text.split("\n") if text else []:
        if line[0] in " \t":
            if open_entry:
                entries[-1][1] += " " + line.strip()
            else:
                skipped += 1
            continue
        name, colon, value = line.partition(":")
        name = name.strip().lower()
        if not colon or not name:
            skipped += 1
            open_entry = False
            continue
        entries.append([name, value.strip()])
        open_entry = True
    fields: dict[str, str] = {}
    duplicates = 0
    for name, value in entries:
        if name in fields:
            if name in DUP_FIELDS:
                duplicates += 1
            continue
        fields[name] = value.strip()
    return Header(fields, duplicates, skipped, latin1, capped)


class ParsedDate(NamedTuple):
    status: str
    value: dt.datetime | None
    side: str | None


MONTHS = {m: i for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}
ZONES = {
    "gmt": 0, "ut": 0, "utc": 0, "z": 0, "est": -5, "edt": -4, "cst": -6, "cdt": -5,
    "mst": -7, "mdt": -6, "pst": -8, "pdt": -7,
}  # fmt: skip
DATE_RE = re.compile(
    r"^(?:[a-z]{3,9}\s*,?\s+)?(\d{1,2})\s+([a-z]{3,9})\.?,?\s+(\d{1,4})\s+"
    r"(\d{1,2}):(\d{2})(?::(\d{2}))?\s*(.*)$"
)
MAX_OFFSET_HOURS = 14
OFFSET_RE = re.compile(r"^([+-])(\d{2}):?(\d{2})$")


def _zone(text: str) -> tuple[bool, int | None]:
    if not text:
        return True, None
    match = OFFSET_RE.match(text)
    if match:
        if int(match[2]) > MAX_OFFSET_HOURS or int(match[3]) > 59:
            return False, None
        seconds = int(match[2]) * 3600 + int(match[3]) * 60
        if match[1] == "-":
            return True, None if seconds == 0 else -seconds
        return True, seconds
    if text in ZONES:
        return True, ZONES[text] * 3600
    return False, None


def parse_date(text: str | None, year_min: int, year_max: int) -> ParsedDate:
    if text is None:
        return ParsedDate("missing", None, None)
    match = DATE_RE.match(COMMENT_RE.sub(" ", text).strip().lower())
    if match is None:
        return ParsedDate("unparsable", None, None)
    day, month, year, hour, minute, second, zone = match.groups()
    known, offset = _zone(zone.strip())
    month_no = MONTHS.get(month[:3])
    if not known or month_no is None:
        return ParsedDate("unparsable", None, None)
    year_no = int(year)
    if len(year) == 2:
        year_no += 2000 if year_no < 50 else 1900
    elif len(year) == 3:
        year_no += 1900
    try:
        naive = dt.datetime(year_no, month_no, int(day), int(hour), int(minute), int(second or 0))
    except ValueError:
        return ParsedDate("unparsable", None, None)
    side = "before" if naive.year < year_min else "after"
    try:
        utc = naive - dt.timedelta(seconds=offset or 0)
    except OverflowError:
        return ParsedDate("out_of_range", None, side)
    if utc.year < year_min:
        return ParsedDate("out_of_range", None, "before")
    if utc.year > year_max:
        return ParsedDate("out_of_range", None, "after")
    return ParsedDate("ok" if offset is not None else "no_offset", utc, None)


def split_addresses(value: str) -> list[tuple[str, str | None]]:
    parts: list[str] = []
    start = 0
    quoted = False
    angle = 0
    for i, ch in enumerate(value):
        if ch == '"':
            quoted = not quoted
        elif quoted:
            continue
        elif ch == "<":
            angle += 1
        elif ch == ">":
            angle = max(0, angle - 1)
        elif ch == "," and not angle:
            parts.append(value[start:i])
            start = i + 1
    parts.append(value[start:])
    out = []
    for part in parts:
        part = part.strip()
        if not part:
            continue
        left, lt, rest = part.partition("<")
        if lt and ">" in rest:
            name = left.strip(NAME_QUOTES) or None
            out.append((rest.partition(">")[0], name))
        else:
            out.append((part, None))
    return out


def normalize(raw: str) -> str:
    value = raw.replace('"', "").replace("<", "").replace(">", "").strip()
    return value.strip("'").strip().lower().lstrip(".")


SHAPE_LETTERS = re.compile(r"[^\W\d_]")
SHAPE_DIGITS = re.compile(r"\d")
SHAPE_WIDTH = 80


def shape(value: str) -> str:
    return SHAPE_DIGITS.sub("9", SHAPE_LETTERS.sub("x", value[:SHAPE_WIDTH]))
