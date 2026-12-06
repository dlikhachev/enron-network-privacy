import pytest

from helpers import ROOT, run


@pytest.mark.parametrize(
    "path",
    [
        "data/x",
        "data/raw/anything.txt",
        "a.key",
        ".env",
        ".env.local",
        "x.parquet",
        "x.tar.gz",
        "physaric_engineering_case_enron.pdf",
    ],
)
def test_ignored(path):
    assert run(["git", "check-ignore", "-q", path]).returncode == 0


@pytest.mark.parametrize(
    "path",
    [
        "src/enron_net/config.py",
        "tests/fixtures/maildir/testperson-a/sent/1.",
        "leak_allowlist.txt",
        "uv.lock",
        ".python-version",
    ],
)
def test_not_ignored(path):
    assert run(["git", "check-ignore", "-q", path]).returncode == 1


def test_nothing_under_data_is_tracked():
    out = run(["git", "ls-files", "data"]).stdout
    assert out.strip() == ""
    assert (ROOT / ".gitignore").read_text().count("data/") >= 1
