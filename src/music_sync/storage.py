"""Small, dependency-free helpers for durable local state."""

from __future__ import print_function

import json
import os
import tempfile


def read_json(path, default=None):
    """Return JSON from *path*, or *default* when the file does not exist."""
    if not os.path.exists(path):
        return default
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def write_json(path, value, private=False):
    """Atomically write UTF-8 JSON and, when requested, make it owner-readable only."""
    directory = os.path.dirname(os.path.abspath(path))
    if not os.path.isdir(directory):
        os.makedirs(directory)
    descriptor, temporary_path = tempfile.mkstemp(prefix=".music-sync-", dir=directory)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(value, handle, ensure_ascii=False, indent=2, sort_keys=True)
            handle.write("\n")
        if private:
            os.chmod(temporary_path, 0o600)
        os.replace(temporary_path, path)
        if private:
            os.chmod(path, 0o600)
    except Exception:
        try:
            os.unlink(temporary_path)
        except OSError:
            pass
        raise
