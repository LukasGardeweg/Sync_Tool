"""Deduplication: since providers don't share activity IDs, "have we already
synced this session to this destination" is answered by a bucketed fuzzy key
plus a human-reviewable fallback for near-misses.
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy.orm import Session

from sync_tool.storage.models import SyncLedgerEntry

_START_TIME_BUCKET_S = 60  # round to the nearest minute
_DURATION_BUCKET_S = 30  # round to the nearest 30s

_FUZZY_START_TOLERANCE = dt.timedelta(minutes=5)
_FUZZY_DURATION_TOLERANCE_FRACTION = 0.10


def compute_dedup_key(sport_type: str, start_time: dt.datetime, duration_s: float) -> str:
    bucketed_start = int(start_time.timestamp() // _START_TIME_BUCKET_S) * _START_TIME_BUCKET_S
    bucketed_duration = round(duration_s / _DURATION_BUCKET_S) * _DURATION_BUCKET_S
    return f"{sport_type}:{bucketed_start}:{bucketed_duration}"


def find_exact_match(db: Session, dedup_key: str, destination_connection_id: int) -> SyncLedgerEntry | None:
    return (
        db.query(SyncLedgerEntry)
        .filter(
            SyncLedgerEntry.dedup_key == dedup_key,
            SyncLedgerEntry.destination_connection_id == destination_connection_id,
        )
        .first()
    )


def find_fuzzy_matches(
    db: Session,
    sport_type: str,
    start_time: dt.datetime,
    duration_s: float,
    destination_connection_id: int,
) -> list[SyncLedgerEntry]:
    """Near-but-not-exact matches: same sport, start time within +/-5 min,
    duration within +/-10%. Returned for human review, never auto-decided.
    """
    low = start_time - _FUZZY_START_TOLERANCE
    high = start_time + _FUZZY_START_TOLERANCE
    duration_low = duration_s * (1 - _FUZZY_DURATION_TOLERANCE_FRACTION)
    duration_high = duration_s * (1 + _FUZZY_DURATION_TOLERANCE_FRACTION)

    return (
        db.query(SyncLedgerEntry)
        .filter(
            SyncLedgerEntry.sport_type == sport_type,
            SyncLedgerEntry.destination_connection_id == destination_connection_id,
            SyncLedgerEntry.start_time >= low,
            SyncLedgerEntry.start_time <= high,
            SyncLedgerEntry.duration_s >= duration_low,
            SyncLedgerEntry.duration_s <= duration_high,
        )
        .all()
    )
