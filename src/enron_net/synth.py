import datetime as dt
import gzip
import io
import random
import tarfile
from dataclasses import dataclass
from pathlib import Path

from . import config

N_PEOPLE = 40
FIRST_MONTH = (2000, 1)
N_MONTHS = 24
PLANTED_MONTH = "2001-12"
OUTSIDE_DOMAINS = tuple(f"partner{i}.example.com" for i in range(1, 7))
FIRST_NAMES = (
    "Alma Bruno Cora Dario Edda Felix Greta Hugo Ines Jonas Kira Leon Mara Nico Olga Pavel "
    "Quinn Rosa Silas Tara Ugo Vera Wim Xenia Yuri Zara Anton Bella Cyrus Dora Emil Frida "
    "Gus Hana Ivo Jana Karl Lena Milo Nora"
).split()


@dataclass(frozen=True)
class Person:
    index: int
    name: str
    address: str
    owner: str


def people() -> list[Person]:
    out = []
    for i, first in enumerate(FIRST_NAMES[:N_PEOPLE]):
        surname = f"Synth{i:02d}"
        out.append(
            Person(
                i,
                f"{first} {surname}",
                f"{first.lower()}.{surname.lower()}@enron.com",
                f"{surname.lower()}-{first[0].lower()}",
            )
        )
    return out


def months() -> list[str]:
    y, m = FIRST_MONTH
    out = []
    for _ in range(N_MONTHS):
        out.append(f"{y}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def _render(date, sender: Person, to, cc, n) -> bytes:
    stamp = date.strftime("%a, %-d %b %Y %H:%M:%S -0800 (PST)")
    lines = [
        f"Message-ID: <synth{n}@fake.example>",
        f"Date: {stamp}",
        f"From: {sender.address}",
    ]
    if to:
        lines.append("To: " + ", ".join(to))
    if cc:
        lines.append("Cc: " + ", ".join(cc))
    lines += [
        f"Subject: SUBJECT-SENTINEL synthetic {n}",
        "Mime-Version: 1.0",
        "Content-Type: text/plain; charset=us-ascii",
        f"X-From: {sender.name}",
        f"X-Folder: \\{sender.owner}\\sent",
        f"X-Origin: {sender.owner.upper()}",
        "",
        f"BODY-SENTINEL synthetic body {n}.",
        "",
        "From: body-leak@example.net",
        "",
    ]
    return "\n".join(lines).encode("utf-8")


def build_corpus(seed: int | None = None) -> dict[str, bytes]:
    rng = random.Random(config.SEED if seed is None else seed)
    crowd = people()
    files: dict[str, bytes] = {}
    counters: dict[tuple[str, str], int] = {}

    def store(owner: str, folder: str, data: bytes) -> None:
        key = (owner, folder)
        counters[key] = counters.get(key, 0) + 1
        files[f"maildir/{owner}/{folder}/{counters[key]}."] = data

    n = 0
    for month in months():
        year, mon = map(int, month.split("-"))
        after = month >= PLANTED_MONTH
        for sender in crowd:
            for _ in range(rng.randint(10, 12) if after else rng.randint(20, 25)):
                n += 1
                pool = [p for p in crowd if p is not sender]
                chosen = rng.sample(pool, rng.randint(1, 3))
                outside_p = 0.4 if after else 0.05
                addresses = [p.address for p in chosen]
                if rng.random() < outside_p:
                    addresses.append(f"contact{rng.randint(1, 30)}@{rng.choice(OUTSIDE_DOMAINS)}")
                split = max(1, len(addresses) - rng.randint(0, len(addresses) // 2))
                to, cc = addresses[:split], addresses[split:]
                date = dt.datetime(
                    year, mon, rng.randint(1, 28), rng.randint(8, 18),
                    rng.randint(0, 59), rng.randint(0, 59),
                )  # fmt: skip
                data = _render(date, sender, to, cc, n)
                store(sender.owner, "sent", data)
                for p in chosen:
                    store(p.owner, "inbox", data)
    return files


def write_maildir(out: str | Path, seed: int | None = None) -> Path:
    out = Path(out)
    for rel, data in build_corpus(seed).items():
        target = out / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    return out


def write_archive(out: str | Path, seed: int | None = None) -> Path:
    return pack_files(build_corpus(seed), out)


def pack_files(files: dict[str, bytes], out: str | Path) -> Path:
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb", compresslevel=1, mtime=0) as gz:
        with tarfile.open(fileobj=gz, mode="w") as tar:
            for rel in sorted(files):
                info = tarfile.TarInfo(rel)
                info.size = len(files[rel])
                info.mtime = 0
                tar.addfile(info, io.BytesIO(files[rel]))
    out.write_bytes(buf.getvalue())
    return out


def pack_directory(root: str | Path, out: str | Path) -> Path:
    root = Path(root)
    files = {
        f"maildir/{p.relative_to(root).as_posix()}": p.read_bytes()
        for p in root.rglob("*")
        if p.is_file()
    }
    return pack_files(files, out)
