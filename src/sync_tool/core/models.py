from __future__ import annotations

import datetime as dt
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict


class NormalizedSession(BaseModel):
    """The common currency passed between providers: one workout/activity."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    sport_type: str
    raw_sport_type: str | None = None
    start_time: dt.datetime  # must be tz-aware, UTC
    duration_s: float
    distance_m: float | None = None
    file_format: Literal["fit", "tcx", "gpx"]
    file_bytes: bytes
    source_provider_key: str
    source_external_id: str | None = None
    raw_metadata: dict[str, Any] = {}
