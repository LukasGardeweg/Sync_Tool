from __future__ import annotations

import datetime as dt

from sqlalchemy import JSON, LargeBinary, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


class ProviderConnection(Base):
    __tablename__ = "provider_connections"

    id: Mapped[int] = mapped_column(primary_key=True)
    provider_key: Mapped[str]
    display_name: Mapped[str]
    config_encrypted: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[dt.datetime] = mapped_column(default=utcnow)
    last_used_at: Mapped[dt.datetime | None] = mapped_column(default=None)


class SyncRun(Base):
    __tablename__ = "sync_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    source_connection_id: Mapped[int]
    destination_connection_id: Mapped[int]
    date_from: Mapped[dt.datetime | None]
    date_to: Mapped[dt.datetime | None]
    status: Mapped[str] = mapped_column(default="pending")  # pending/running/success/partial/failed
    started_at: Mapped[dt.datetime] = mapped_column(default=utcnow)
    finished_at: Mapped[dt.datetime | None] = mapped_column(default=None)
    summary_json: Mapped[dict] = mapped_column(JSON, default=dict)


class SyncLedgerEntry(Base):
    __tablename__ = "sync_ledger"
    __table_args__ = (UniqueConstraint("dedup_key", "destination_connection_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    dedup_key: Mapped[str] = mapped_column(index=True)
    sport_type: Mapped[str]
    start_time: Mapped[dt.datetime]
    duration_s: Mapped[float]
    distance_m: Mapped[float | None]
    source_provider_key: Mapped[str]
    source_external_id: Mapped[str | None]
    destination_provider_key: Mapped[str]
    destination_connection_id: Mapped[int]
    destination_external_id: Mapped[str | None]
    sync_run_id: Mapped[int | None]
    uploaded_at: Mapped[dt.datetime] = mapped_column(default=utcnow)
    status: Mapped[str] = mapped_column(default="uploaded")  # uploaded/skipped_duplicate/failed/needs_review
    notes: Mapped[str | None] = mapped_column(default=None)


class SyncLogEntry(Base):
    __tablename__ = "sync_log_entries"

    id: Mapped[int] = mapped_column(primary_key=True)
    sync_run_id: Mapped[int]
    timestamp: Mapped[dt.datetime] = mapped_column(default=utcnow)
    level: Mapped[str] = mapped_column(default="info")
    message: Mapped[str]
