import re
import unicodedata
from typing import NamedTuple

DROP_TOKENS = frozenset({"jr", "sr", "ii", "iii"})
TITLE_TOKENS = frozenset({"vp", "md", "phd", "esq", "cpa"})
ESCAPE_RE = re.compile(r"\+([0-9a-f]{2})")
IMCEA_PREFIX = "imceanotes-"


class Name(NamedTuple):
    key: str
    initial: str


def _letters(text: str) -> list[str]:
    return re.sub(r"[^a-z]+", " ", text).split()


def _tokens(text: str) -> list[str] | None:
    text = text.partition("<")[0]
    if "@" in text or "/" in text:
        return None
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    if "," in text:
        last, _, rest = text.partition(",")
        if all(t in DROP_TOKENS | TITLE_TOKENS for t in _letters(rest)):
            text = last
        else:
            text = rest + " " + last
    return [t for t in _letters(text) if t not in DROP_TOKENS]


def name_key(text: str | None) -> Name | None:
    tokens = _tokens(text) if text else None
    if not tokens or len(tokens) < 2:
        return None
    initial = tokens[1][0] if len(tokens) > 2 else ""
    return Name(tokens[0] + " " + tokens[-1], initial)


def is_one_word(text: str | None) -> bool:
    tokens = _tokens(text) if text else None
    return tokens is not None and len(tokens) == 1


def exact_display(text: str) -> str:
    return "".join(text.lower().split())


def address_name(address_norm: str, kind: str) -> Name | None:
    value = address_norm.strip().lower()
    if kind == "exchange":
        return None
    if kind == "lotus":
        if value.startswith(IMCEA_PREFIX):
            local = value[len(IMCEA_PREFIX) :].rpartition("@")[0] or value[len(IMCEA_PREFIX) :]
            value = ESCAPE_RE.sub(lambda m: chr(int(m.group(1), 16)), local)
        return name_key(value.partition("/")[0].partition("@")[0])
    parts = value.partition("@")[0].split(".")
    if not all(p.isascii() and p.isalpha() for p in parts):
        return None
    if len(parts) == 2:
        return Name(parts[0] + " " + parts[1], "")
    if len(parts) == 3 and len(parts[1]) == 1:
        return Name(parts[0] + " " + parts[2], parts[1])
    return None


def split_names(raw: str) -> list[str]:
    has_angle = "<" in raw
    entries: list[str] = []
    current: list[str] = []
    depth, quote = 0, False
    for ch in raw:
        if ch == '"' and depth == 0:
            quote = not quote
        elif ch == "<" and not quote:
            depth += 1
            continue
        elif ch == ">" and not quote and depth:
            depth -= 1
            if depth == 0:
                entries.append("".join(current))
                current = []
            continue
        elif ch == "," and not quote and depth == 0 and not has_angle:
            entries.append("".join(current))
            current = []
            continue
        if depth == 0:
            current.append(ch)
    entries.append("".join(current))
    cleaned = (e.strip(" ,\t").strip("\"'").strip() for e in entries)
    return [e for e in cleaned if e]
