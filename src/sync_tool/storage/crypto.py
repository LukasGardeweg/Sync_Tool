"""Local encryption-at-rest for provider connection config (tokens, credentials).

Single-user, local-only threat model: the key lives next to the database on
the same machine. This protects against casual disk/backup exposure, not
against an attacker with access to the user's own account.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from cryptography.fernet import Fernet

from sync_tool.storage.paths import DATA_DIR

_KEY_PATH = DATA_DIR / ".secret.key"


def _load_or_create_key() -> bytes:
    if _KEY_PATH.exists():
        return _KEY_PATH.read_bytes()
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    key = Fernet.generate_key()
    _KEY_PATH.write_bytes(key)
    return key


def _fernet() -> Fernet:
    return Fernet(_load_or_create_key())


def encrypt_config(config: dict[str, Any]) -> bytes:
    payload = json.dumps(config).encode("utf-8")
    return _fernet().encrypt(payload)


def decrypt_config(blob: bytes) -> dict[str, Any]:
    payload = _fernet().decrypt(blob)
    return json.loads(payload.decode("utf-8"))
