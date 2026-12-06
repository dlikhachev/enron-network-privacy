import shutil
import sys

import pytest

from helpers import ROOT, at, run

HOOK = ROOT / ".githooks" / "pre-commit"


@pytest.fixture
def repo(tmp_path):
    run(["git", "init", "-q", str(tmp_path)])
    hooks = tmp_path / ".githooks"
    hooks.mkdir()
    shutil.copy(HOOK, hooks / "pre-commit")
    run(["git", "config", "core.hooksPath", ".githooks"], cwd=tmp_path)
    return tmp_path


def commit(repo, name, content=b"hello\n"):
    path = repo / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    run(["git", "add", "-f", name], cwd=repo)
    return run(
        ["git", "-c", "user.name=t", "-c", "user.email=t.test", "commit", "-q", "-m", "x"],
        cwd=repo,
        env={"ENRON_PYTHON": sys.executable},
    )


def test_allows_clean_file(repo):
    result = commit(repo, "notes.md", b"plain text\n")
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize(
    "name",
    ["data/x.txt", "data/raw/a.csv", "a.key", "sub/.env", ".env.local", "x.parquet", "x.tar.gz"],
)
def test_blocks_forbidden_paths(repo, name):
    result = commit(repo, name)
    assert result.returncode != 0
    assert "blocked" in result.stderr


def test_blocks_big_file(repo):
    result = commit(repo, "big.txt", b"a" * (6 * 1024 * 1024))
    assert result.returncode != 0
    assert "blocked big.txt" in result.stderr


def test_blocks_email_address(repo):
    result = commit(repo, "notes.md", (at("someone", "mail.test") + "\n").encode())
    assert result.returncode != 0
    output = result.stdout + result.stderr
    assert "email address" in output
    assert "someone" not in output


def test_blocks_marker_word(repo):
    result = commit(repo, "notes.md", b"BODY-SENTINEL here\n")
    assert result.returncode != 0


@pytest.mark.parametrize("name", ["tests/fixtures/a", "tests/expected/a.json"])
def test_skips_scan_for_fixtures_and_expected(repo, name):
    result = commit(repo, name, b"BODY-SENTINEL\n")
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize(
    "name", ["docs/results.md", "src/mod.py", "tests/test_x.py", "scripts/a.sh"]
)
def test_scans_docs_src_tests_scripts(repo, name):
    result = commit(repo, name, b"BODY-SENTINEL\n")
    assert result.returncode != 0


def test_named_skip_list_exempts_only_listed_files(repo):
    (repo / ".leakscan_skip").write_text("docs/special.md\n")
    run(["git", "add", ".leakscan_skip"], cwd=repo)
    assert commit(repo, "docs/special.md", b"BODY-SENTINEL\n").returncode == 0
    assert commit(repo, "docs/other.md", b"BODY-SENTINEL\n").returncode != 0


def test_blocks_nested_data_folder(repo):
    assert commit(repo, "pkg/data/x.txt").returncode != 0


def test_scans_staged_content_not_working_tree(repo):
    path = repo / "notes.md"
    path.write_text(at("someone", "mail.test") + "\n")
    run(["git", "add", "notes.md"], cwd=repo)
    path.write_text("clean now\n")
    result = run(
        ["git", "-c", "user.name=t", "-c", "user.email=t.test", "commit", "-q", "-m", "x"],
        cwd=repo,
        env={"ENRON_PYTHON": sys.executable},
    )
    assert result.returncode != 0
    path.write_text(at("someone", "mail.test") + "\n")
    run(["git", "add", "notes.md"], cwd=repo)
    path.write_text("clean now\n")
    run(["git", "add", "notes.md"], cwd=repo)
    path.write_text(at("someone", "mail.test") + "\n")
    ok = run(
        ["git", "-c", "user.name=t", "-c", "user.email=t.test", "commit", "-q", "-m", "x"],
        cwd=repo,
        env={"ENRON_PYTHON": sys.executable},
    )
    assert ok.returncode == 0, ok.stderr


def test_skip_list_is_read_from_the_staged_version(repo):
    (repo / ".leakscan_skip").write_text("docs/special.md\n")
    run(["git", "add", ".leakscan_skip"], cwd=repo)
    run(["git", "-c", "user.name=t", "-c", "user.email=t.test", "commit", "-qm", "s"], cwd=repo)
    (repo / ".leakscan_skip").write_text("docs/special.md\ndocs/sneaky.md\n")
    assert commit(repo, "docs/sneaky.md", b"BODY-SENTINEL\n").returncode != 0


def test_staged_allowlist_exempts_exact_strings_in_src(repo):
    (repo / "leak_allowlist.txt").write_text("BODY-SENTINEL | src/ # src\n")
    (repo / ".leakscan_skip").write_text("leak_allowlist.txt\n")
    run(["git", "add", "leak_allowlist.txt", ".leakscan_skip"], cwd=repo)
    assert commit(repo, "src/a.md", b"BODY-SENTINEL\n").returncode == 0
    assert commit(repo, "src/b.md", b"SUBJECT-SENTINEL\n").returncode != 0
