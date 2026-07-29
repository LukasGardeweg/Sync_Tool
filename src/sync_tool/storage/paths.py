"""Central place for on-disk locations, so tests can override DATA_DIR before import."""

from __future__ import annotations

import os
from pathlib import Path

DATA_DIR = Path(os.environ.get("SYNC_TOOL_DATA_DIR", "data")).resolve()
CACHE_DIR = DATA_DIR / "cache"
DB_PATH = DATA_DIR / "app.db"
