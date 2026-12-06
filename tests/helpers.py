import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = Path(__file__).parent / "fixtures" / "maildir"
EXPECTED = Path(__file__).parent / "expected"


def run(cmd, cwd=ROOT, env=None, **kw):
    full_env = {**os.environ, **(env or {})}
    return subprocess.run(cmd, cwd=cwd, env=full_env, capture_output=True, text=True, **kw)


def at(local: str, domain: str) -> str:
    return local + "@" + domain
