from pathlib import Path

import pytest

from enron_net import keys, synth
from helpers import FIXTURES, ROOT


@pytest.fixture(autouse=True)
def throwaway_key(tmp_path_factory, monkeypatch):
    folder = tmp_path_factory.mktemp("keys")
    folder.chmod(0o700)
    path = folder / "hmac.key"
    keys.create_key(path)
    monkeypatch.setenv("ENRON_KEY_FILE", str(path))
    monkeypatch.chdir(ROOT)
    return path


@pytest.fixture(scope="session")
def fixture_archive(tmp_path_factory) -> Path:
    return synth.pack_directory(FIXTURES, tmp_path_factory.mktemp("fx") / "fixture.tar.gz")


@pytest.fixture(scope="session")
def corpus() -> dict[str, bytes]:
    return synth.build_corpus()
