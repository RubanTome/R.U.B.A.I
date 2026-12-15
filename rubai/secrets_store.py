"""Where R.U.B.A.I keeps the secrets of your plugins (API keys, tokens).

Secrets never leave this computer and never reach the browser: the app only
learns whether a secret is set. They are kept, in this order of preference:

1. in the system's credential vault through `keyring` (Windows Credential
   Manager, macOS Keychain, the Secret Service on Linux);
2. otherwise in ~/.rubai/secrets.json, readable by your user account only.

RUBAI_SECRETS=keyring or RUBAI_SECRETS=file forces one of them.
Nothing here is ever logged, and the repository never contains a secret:
~/.rubai is outside of it.
"""

from __future__ import annotations

import json
import logging
import os
import threading
from pathlib import Path
from typing import Protocol

log = logging.getLogger(__name__)

SERVICE = "R.U.B.A.I"
SECRETS_FILE = "secrets.json"


class Backend(Protocol):
    name: str

    def get(self, key: str) -> str | None: ...
    def set(self, key: str, value: str) -> None: ...
    def delete(self, key: str) -> None: ...


class KeyringBackend:
    """The operating system's credential vault."""

    name = "keyring"

    def __init__(self) -> None:
        import keyring

        self._keyring = keyring

    def get(self, key: str) -> str | None:
        return self._keyring.get_password(SERVICE, key)

    def set(self, key: str, value: str) -> None:
        self._keyring.set_password(SERVICE, key, value)

    def delete(self, key: str) -> None:
        try:
            self._keyring.delete_password(SERVICE, key)
        except self._keyring.errors.PasswordDeleteError:
            pass


class FileBackend:
    """A JSON file only your user account can read (chmod 600)."""

    name = "file"

    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.Lock()

    def _read(self) -> dict[str, str]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return {k: v for k, v in data.items() if isinstance(v, str)}

    def _write(self, data: dict[str, str]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        # Created with owner-only rights from the start, then swapped in.
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f)
        os.replace(tmp, self.path)
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass

    def get(self, key: str) -> str | None:
        with self._lock:
            return self._read().get(key)

    def set(self, key: str, value: str) -> None:
        with self._lock:
            data = self._read()
            data[key] = value
            self._write(data)

    def delete(self, key: str) -> None:
        with self._lock:
            data = self._read()
            if data.pop(key, None) is not None:
                self._write(data)


def _keyring_usable() -> bool:
    try:
        import keyring
        from keyring.backends import fail
    except ImportError:
        return False
    try:
        backend = keyring.get_keyring()
    except Exception:  # noqa: BLE001 - a broken vault: use the file
        return False
    return not isinstance(backend, fail.Keyring) and backend.priority > 0


class SecretStore:
    """Read and write secrets by name ("notion:NOTION_TOKEN")."""

    def __init__(self, home: Path, backend: Backend | None = None) -> None:
        if backend is None:
            choice = os.getenv("RUBAI_SECRETS", "auto").strip().lower()
            if choice == "keyring" or (choice == "auto" and _keyring_usable()):
                backend = KeyringBackend()
            else:
                backend = FileBackend(home / SECRETS_FILE)
        self.backend = backend

    @property
    def where(self) -> str:
        """Where secrets are kept, in words for the app."""
        if self.backend.name == "keyring":
            return "your system's credential vault"
        return "a private file in your R.U.B.A.I folder"

    def get(self, key: str) -> str | None:
        try:
            return self.backend.get(key) or None
        except Exception:  # noqa: BLE001 - never crash, never log the value
            log.warning("Could not read a secret from %s.", self.backend.name)
            return None

    def has(self, key: str) -> bool:
        return self.get(key) is not None

    def set(self, key: str, value: str) -> None:
        value = value.strip()
        if not value:
            self.delete(key)
            return
        self.backend.set(key, value)

    def delete(self, key: str) -> None:
        try:
            self.backend.delete(key)
        except Exception:  # noqa: BLE001
            log.warning("Could not delete a secret from %s.", self.backend.name)
