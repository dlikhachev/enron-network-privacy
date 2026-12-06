import os
import stat
import subprocess
import sys

import pytest

from enron_net import config, keys
from helpers import ROOT


def test_create_sets_mode_600_and_32_bytes(tmp_path):
    path = keys.create_key(tmp_path / "k" / "hmac.key")
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert len(path.read_bytes()) == 32
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700


def test_refuses_overwrite(tmp_path):
    path = keys.create_key(tmp_path / "hmac.key")
    before = path.read_bytes()
    with pytest.raises(keys.KeyFileError, match="refusing to overwrite"):
        keys.create_key(path)
    assert path.read_bytes() == before


def test_load_roundtrip(tmp_path):
    folder = tmp_path / "k"
    path = keys.create_key(folder / "hmac.key")
    assert keys.load_key(path) == path.read_bytes()


@pytest.mark.parametrize("mode", [0o640, 0o604, 0o644, 0o660])
def test_refuses_key_readable_by_others(tmp_path, mode):
    path = keys.create_key(tmp_path / "k" / "hmac.key")
    path.chmod(mode)
    with pytest.raises(keys.KeyFileError, match="accessible by others"):
        keys.load_key(path)


def test_refuses_folder_writable_by_others(tmp_path):
    path = keys.create_key(tmp_path / "k" / "hmac.key")
    path.parent.chmod(0o777)
    with pytest.raises(keys.KeyFileError, match="folder is writable"):
        keys.load_key(path)


def test_refuses_wrong_length(tmp_path):
    folder = tmp_path / "k"
    folder.mkdir(mode=0o700)
    path = folder / "hmac.key"
    path.write_bytes(b"short")
    path.chmod(0o600)
    with pytest.raises(keys.KeyFileError, match="exactly 32 bytes"):
        keys.load_key(path)


def test_missing_key_message(tmp_path):
    with pytest.raises(keys.KeyFileError, match="make key"):
        keys.load_key(tmp_path / "nope.key")


def test_env_var_points_to_key_file(throwaway_key):
    assert config.key_path() == throwaway_key
    assert len(keys.load_key()) == 32


def test_cli_never_prints_key(tmp_path):
    path = tmp_path / "k" / "hmac.key"
    env = {**os.environ, "ENRON_KEY_FILE": str(path)}
    cmd = [sys.executable, "-m", "enron_net", "key"]
    first = subprocess.run(cmd, env=env, cwd=ROOT, capture_output=True, text=True)
    assert first.returncode == 0
    secret = path.read_bytes()
    assert secret.hex() not in first.stdout + first.stderr
    second = subprocess.run(cmd, env=env, cwd=ROOT, capture_output=True, text=True)
    assert second.returncode != 0
    assert secret.hex() not in second.stdout + second.stderr
    assert path.read_bytes() == secret
    again = subprocess.run(
        cmd + ["--if-missing"], env=env, cwd=ROOT, capture_output=True, text=True
    )
    assert again.returncode == 0


def test_refuses_key_owned_by_someone_else(tmp_path, monkeypatch):
    path = keys.create_key(tmp_path / "k" / "hmac.key")
    monkeypatch.setattr(os, "getuid", lambda: path.stat().st_uid + 1)
    with pytest.raises(keys.KeyFileError, match="not owned"):
        keys.load_key(path)
