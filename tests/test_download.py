import hashlib

import pytest

from helpers import ROOT, run

SCRIPT = str(ROOT / "scripts" / "download.sh")
PAYLOAD = b"fake archive bytes\n" * 5000


@pytest.fixture
def source(tmp_path):
    path = tmp_path / "src.bin"
    path.write_bytes(PAYLOAD)
    return path


def env_for(source, dest, size=None, sha=None):
    return {
        "URL": "file://" + str(source),
        "DEST": str(dest),
        "EXPECTED_SIZE": str(size or len(PAYLOAD)),
        "EXPECTED_SHA256": sha or hashlib.sha256(PAYLOAD).hexdigest(),
    }


def test_downloads_and_verifies(source, tmp_path):
    dest = tmp_path / "raw" / "a.tar.gz"
    result = run(["bash", SCRIPT], env=env_for(source, dest))
    assert result.returncode == 0, result.stderr
    assert dest.read_bytes() == PAYLOAD


def test_skips_when_present_and_ok(source, tmp_path):
    dest = tmp_path / "a.tar.gz"
    dest.write_bytes(PAYLOAD)
    env = env_for(source, dest)
    env["URL"] = "file:///does/not/exist"
    result = run(["bash", SCRIPT], env=env)
    assert result.returncode == 0
    assert "skipping" in result.stdout


def test_wrong_hash_fails_and_keeps_file(source, tmp_path):
    dest = tmp_path / "a.tar.gz"
    result = run(["bash", SCRIPT], env=env_for(source, dest, sha="0" * 64))
    assert result.returncode != 0
    assert "SHA-256 mismatch" in result.stderr
    assert dest.read_bytes() == PAYLOAD


def test_wrong_hash_on_existing_file_keeps_it(source, tmp_path):
    dest = tmp_path / "a.tar.gz"
    dest.write_bytes(PAYLOAD)
    result = run(["bash", SCRIPT], env=env_for(source, dest, sha="f" * 64))
    assert result.returncode != 0
    assert dest.read_bytes() == PAYLOAD


def test_wrong_size_fails_and_keeps_file(source, tmp_path):
    dest = tmp_path / "a.tar.gz"
    result = run(["bash", SCRIPT], env=env_for(source, dest, size=len(PAYLOAD) + 1))
    assert result.returncode != 0
    assert "size mismatch" in result.stderr
    assert dest.exists()


def test_resumes_partial_file(source, tmp_path):
    dest = tmp_path / "a.tar.gz"
    dest.write_bytes(PAYLOAD[:1000])
    result = run(["bash", SCRIPT], env=env_for(source, dest))
    assert result.returncode == 0, result.stderr
    assert dest.read_bytes() == PAYLOAD


def test_pinned_defaults_are_set():
    text = (ROOT / "scripts" / "download.sh").read_text()
    assert "443254787" in text
    assert "b3da1b3fe0369ec3140bb4fbce94702c33b7da810ec15d718b3fadf5cd748ca7" in text
