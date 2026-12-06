import hashlib
import json
import re

import pytest

from enron_net import synth
from enron_net.__main__ import STAGES
from helpers import ROOT, run


def test_all_dry_run_order():
    out = run(["make", "-n", "all"]).stdout
    steps = re.findall(r"enron_net (\w+)", out)
    assert steps == [
        "key",
        "ingest",
        "clean",
        "identity",
        "analyze",
        "risk",
        "report",
        "pdf",
        "leakscan",
    ]
    assert out.index("uv sync") < out.index("key --if-missing") < out.index("download.sh")
    assert out.index("download.sh") < out.index("enron_net ingest")


@pytest.fixture(scope="module")
def synth_run(tmp_path_factory):
    base = tmp_path_factory.mktemp("synth_all")
    archive = synth.write_archive(base / "synth.tar.gz")
    payload = archive.read_bytes()
    result = run(
        ["make", "all"],
        env={
            "DEST": str(archive),
            "RAW": str(archive),
            "DATA_DIR": str(base / "data"),
            "REPORTS_DIR": str(base / "deliverables"),
            "EXPECTED_SIZE": str(len(payload)),
            "EXPECTED_SHA256": hashlib.sha256(payload).hexdigest(),
        },
    )
    return base, result


def test_all_passes_every_stage(synth_run):
    base, result = synth_run
    assert result.returncode == 0, result.stderr[-1500:]
    for stage in STAGES:
        assert f"{stage}: failed" not in result.stderr
    assert "analyze: done" in result.stderr and "report: done" in result.stderr
    assert "risk: done" in result.stderr
    assert (base / "data" / "work" / "report" / "risk.json").exists()
    assert (base / "data" / "work" / "emails.parquet").exists()
    text = (base / "deliverables" / "PRESENTATION.md").read_text()
    short = text.split("## 1. In short")[1].split("## 2.")[0]
    for lead in ("Finding", "What changed in December 2001", "What we looked at", "Privacy"):
        assert f"**{lead}.**" in short
    assert "*The question we checked:" in short
    assert (base / "deliverables" / "figures" / "network.png").exists()
    assert not (base / "deliverables" / "figures" / "finding.png").exists()
    for name in ("PRESENTATION", "APPENDIX"):
        assert (base / "deliverables" / f"{name}.pdf").read_bytes().startswith(b"%PDF")
    appendix = (base / "deliverables" / "APPENDIX.md").read_text()
    assert appendix.startswith("# Technical appendix")
    assert "(APPENDIX.md)" in text and "## 7. Evidence" in text


def test_synth_corpus_planted_december_2001_change_is_found(synth_run):
    base, _ = synth_run
    doc = json.loads((base / "data" / "work" / "report" / "analyze.json").read_text())
    evidence = next(b for b in doc["blocks"] if b["id"] == "evidence")
    dec = {r[0]: r for r in evidence["rows"] if r[1] == "Dec 2001"}
    sent = dec["Emails sent"]
    outside = dec["Sent mail going outside Enron"]
    assert sent[5]["value"] < 0 and outside[4]["value"] > 0
    appendix = (base / "deliverables" / "APPENDIX.md").read_text()
    assert (
        "We found no sign in owners' sent mail that anything changed before the bankruptcy"
        in appendix
    )
    risk = json.loads((base / "data" / "work" / "report" / "risk.json").read_text())
    assert any(b["id"] == "risk_simple" for b in risk["blocks"])


def test_stage_targets_exist():
    out = run(
        ["make", "-n", "ingest", "clean-step", "identity", "analyze", "risk", "report"]
    ).stdout
    assert re.findall(r"enron_net (\w+)", out) == list(STAGES)


def test_clean_removes_only_generated_files_and_slides_are_gone():
    makefile = (ROOT / "Makefile").read_text()
    assert "slides" not in makefile and not (ROOT / "slides").exists()
    clean = run(["make", "-n", "clean"]).stdout
    assert "data/raw" not in clean and "data/private" in clean
    assert "deliverables/PRESENTATION.md" in clean and "deliverables/APPENDIX.md" in clean
    assert "deliverables/figures" in clean
    assert "deliverables/*.pdf" not in clean
    assert all(
        f"deliverables/{n}.pdf" in clean
        for n in ("PRESENTATION", "APPENDIX", "DECISIONS", "AI_WORKFLOW")
    )
    assert "DECISIONS.md" not in clean and "AI_WORKFLOW.md" not in clean
    assert "deliverables " not in clean and not clean.strip().endswith("deliverables")


def test_deliverables_layout_and_no_public_link_into_docs():
    names = {p.name for p in (ROOT / "deliverables").glob("*.md")}
    assert names == {"PRESENTATION.md", "APPENDIX.md", "DECISIONS.md", "AI_WORKFLOW.md"}
    pdfs = {p.name for p in (ROOT / "deliverables").glob("*.pdf")}
    assert pdfs == {n.replace(".md", ".pdf") for n in names}
    assert (ROOT / "deliverables" / "figures" / "network.png").exists()
    public = [ROOT / "README.md", *(ROOT / "deliverables").glob("*.md")]
    for path in public:
        assert "docs/" not in path.read_text(), path.name
    assert (ROOT / "deliverables" / "DECISIONS.md").read_text().split().__len__() <= 500
    tracked = run(["git", "ls-files", "docs"]).stdout.split()
    assert tracked == []
    assert "docs/" in (ROOT / ".gitignore").read_text().splitlines()


def test_code_and_tests_do_not_read_docs():
    for path in (ROOT / "src").rglob("*.py"):
        text = path.read_text()
        assert '"docs"' not in text and "docs/" not in text.replace("`docs/", ""), path.name
    for path in (ROOT / "tests").rglob("*.py"):
        if path.name == "test_make.py":
            continue
        text = path.read_text()
        assert "ASSUMPTIONS.md" not in text and "docs/specs" not in text, path.name


def test_ci_file_pins_uv_and_runs_make_test():
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text()
    assert re.search(r"astral-sh/setup-uv@[0-9a-f]{40}", ci)
    assert re.search(r"actions/checkout@[0-9a-f]{40}", ci)
    assert "uv sync --frozen" in ci and "make test" in ci
    assert "download" not in ci


def test_python_version_pinned():
    assert (ROOT / ".python-version").read_text().strip() == "3.12"
