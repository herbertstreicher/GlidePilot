"""Atomic, opt-in settings stored outside the signed app."""
from contextlib import suppress
import os
import tempfile


def enabled(path):
    try:
        if path.is_file() and not path.is_symlink():
            with path.open('rb') as f:
                return f.read(4) == b'on\n'
    except OSError:
        pass
    return False


def save(path, on):
    if not on:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        try:
            tmp.write(b'on\n')
            tmp.close()
            os.replace(tmp.name, path)
        finally:
            with suppress(FileNotFoundError):
                os.unlink(tmp.name)
