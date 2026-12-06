import re
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

import pypandoc
import typst

from . import config

DOCS = ("PRESENTATION", "APPENDIX", "DECISIONS", "AI_WORKFLOW")
FIXED_TIME = datetime(2001, 1, 1, tzinfo=UTC)
H1 = re.compile(r"^# +(.+?)\s*$", re.MULTILINE)
PREAMBLE = """\
#set document(title: "{title}", author: (), date: datetime(year: 2001, month: 1, day: 1))
#set page(paper: "a4", margin: (x: 2cm, y: 2.2cm), numbering: "1 / 1", number-align: center)
#set text(font: "Libertinus Serif", size: 10.5pt)
#set par(justify: false, leading: 0.6em)
#set heading(numbering: none)
#show heading.where(level: 1): set text(size: 20pt)
#show heading.where(level: 2): set text(size: 14pt)
#show raw: set text(font: "DejaVu Sans Mono", size: 8.5pt)
#show raw.where(block: true): block.with(
  fill: luma(245), inset: 8pt, radius: 3pt, width: 100%,
)
#set table(stroke: 0.5pt + luma(120), inset: 5pt)
#show table: set text(size: 7.5pt)
#show table.cell.where(y: 0): set text(weight: "bold")
#show table.cell.where(y: 0): set table.cell(fill: luma(230))
#show figure: set block(breakable: true)
#set image(width: 100%)
"""


def title_of(markdown: str, fallback: str) -> str:
    match = H1.search(markdown)
    return match.group(1) if match else fallback


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace('"', '\\"')


def render(markdown_path: Path) -> bytes:
    text = markdown_path.read_text(encoding="utf-8")
    body = pypandoc.convert_text(
        text, "typst", format="gfm+implicit_figures", extra_args=["--wrap=none"]
    )
    title = _escape(title_of(text, markdown_path.stem))
    source = PREAMBLE.format(title=title) + body
    compile_typst = cast(Callable[..., bytes], typst.compile)
    out = compile_typst(
        source.encode("utf-8"),
        root=str(markdown_path.parent),
        timestamp=FIXED_TIME,
        ignore_system_fonts=True,
    )
    return out


def build(directory: Path) -> list[Path]:
    written = []
    for name in DOCS:
        source = directory / f"{name}.md"
        if not source.exists():
            print(f"pdf: {source} not found, skipped", file=sys.stderr)
            continue
        target = directory / f"{name}.pdf"
        target.write_bytes(render(source))
        written.append(target)
    return written


def main() -> int:
    for path in build(config.reports_dir()):
        print(f"pdf: wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
