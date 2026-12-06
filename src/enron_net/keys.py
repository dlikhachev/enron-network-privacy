import os
import secrets
import stat
from pathlib import Path

from . import config

KEY_BYTES = 32


class KeyFileError(Exception):
    pass


def create_key(path: Path | None = None) -> Path:
    path = path or config.key_path()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        raise KeyFileError(f"key file already exists, refusing to overwrite: {path}") from None
    with os.fdopen(fd, "wb") as f:
        f.write(secrets.token_bytes(KEY_BYTES))
    os.chmod(path, 0o600)
    return path


def load_key(path: Path | None = None) -> bytes:
    path = path or config.key_path()
    try:
        st = path.stat()
    except FileNotFoundError:
        raise KeyFileError(f"key file not found: {path} (run `make key`)") from None
    if st.st_uid != os.getuid():
        raise KeyFileError(f"key file is not owned by the current user: {path}")
    if st.st_mode & (stat.S_IRWXG | stat.S_IRWXO):
        raise KeyFileError(f"key file is accessible by others, run `chmod 600 {path}`")
    if path.parent.stat().st_mode & (stat.S_IWGRP | stat.S_IWOTH):
        raise KeyFileError(f"key folder is writable by others, run `chmod 700 {path.parent}`")
    key = path.read_bytes()
    if len(key) != KEY_BYTES:
        raise KeyFileError(f"key file must hold exactly {KEY_BYTES} bytes: {path}")
    return key
