import shutil

import pytest

from enron_net import leakscan, pdf
from helpers import ROOT, at

DELIVERABLES = ROOT / "deliverables"


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    out = tmp_path_factory.mktemp("pdf")
    shutil.copytree(DELIVERABLES, out / "d")
    return out / "d", pdf.build(out / "d")


def test_pdfs_are_generated(built):
    directory, written = built
    assert {p.name for p in written} == {f"{n}.pdf" for n in pdf.DOCS}
    for path in written:
        assert path.read_bytes().startswith(b"%PDF")


def test_render_is_deterministic():
    md = DELIVERABLES / "DECISIONS.md"
    assert pdf.render(md) == pdf.render(md)


def test_committed_pdfs_match_fresh_render():
    for name in pdf.DOCS:
        committed = (DELIVERABLES / f"{name}.pdf").read_bytes()
        assert committed == pdf.render(DELIVERABLES / f"{name}.md"), name


def test_metadata_has_no_path_or_user(built):
    from pypdf import PdfReader

    directory, written = built
    for path in written:
        raw = path.read_bytes()
        for needle in (str(ROOT), str(directory), "/Users/", "/home/", "/tmp/"):
            if len(needle) <= 4:
                continue
            assert needle.encode() not in raw
        meta = PdfReader(path).metadata
        assert meta is not None and not meta.author
        assert meta.title and "/" not in meta.title


def test_title_comes_from_h1(built):
    from pypdf import PdfReader

    directory, _ = built
    meta = PdfReader(directory / "DECISIONS.pdf").metadata
    assert meta is not None and meta.title == "Decisions"


def test_leakscan_covers_committed_pdfs():
    assert "deliverables" in leakscan.DEFAULT_PATHS
    names = {p.name for p in leakscan.iter_files(["deliverables"])}
    assert {f"{n}.pdf" for n in pdf.DOCS} <= names


def test_leakscan_flags_address_in_rendered_pdf(tmp_path):
    (tmp_path / "X.md").write_text("# Leaky\n\nwrite to " + at("someone", "mail.test") + "\n")
    path = tmp_path / "X.pdf"
    path.write_bytes(pdf.render(tmp_path / "X.md"))
    found = leakscan.scan_file(path, None, {})
    assert {f.reason for f in found} == {"email address"}
