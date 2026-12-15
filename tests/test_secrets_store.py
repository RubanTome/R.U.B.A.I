import os
import sys

import pytest

from rubai.secrets_store import FileBackend, SecretStore


def test_file_backend_round_trip(tmp_path):
    store = SecretStore(tmp_path, backend=FileBackend(tmp_path / "secrets.json"))
    assert store.get("notion:NOTION_TOKEN") is None
    store.set("notion:NOTION_TOKEN", "  ntn_abc  ")
    assert store.get("notion:NOTION_TOKEN") == "ntn_abc"
    assert store.has("notion:NOTION_TOKEN")
    store.set("notion:NOTION_TOKEN", "")  # empty = remove
    assert not store.has("notion:NOTION_TOKEN")


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX file modes")
def test_secret_file_is_private(tmp_path):
    path = tmp_path / "secrets.json"
    SecretStore(tmp_path, backend=FileBackend(path)).set("k", "v")
    assert oct(os.stat(path).st_mode & 0o777) == "0o600"


def test_file_is_used_when_asked(tmp_path, monkeypatch):
    monkeypatch.setenv("RUBAI_SECRETS", "file")
    store = SecretStore(tmp_path)
    assert store.backend.name == "file"
    assert "private file" in store.where
