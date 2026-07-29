"""Orchestrates one sync run: pull sessions from a source, dedup, push to a
destination, recording every decision in the ledger and log tables so a
run is safe to re-trigger and its history is inspectable in the web UI.
"""

from __future__ import annotations

import datetime as dt
import logging
from pathlib import Path

from sqlalchemy.orm import Session

from sync_tool.core.dedup import compute_dedup_key, find_exact_match, find_fuzzy_matches
from sync_tool.core.models import NormalizedSession
from sync_tool.providers.base import BaseProvider
from sync_tool.providers.exceptions import NotSupportedByProvider
from sync_tool.providers.registry import get_provider
from sync_tool.storage.crypto import decrypt_config
from sync_tool.storage.models import ProviderConnection, SyncLedgerEntry, SyncLogEntry, SyncRun

logger = logging.getLogger(__name__)


def _log(db: Session, sync_run_id: int, level: str, message: str) -> None:
    db.add(SyncLogEntry(sync_run_id=sync_run_id, level=level, message=message))
    db.commit()
    getattr(logger, level, logger.info)(message)


def iter_source_sessions(
    provider: BaseProvider,
    connection: ProviderConnection,
    date_from: dt.datetime | None,
    date_to: dt.datetime | None,
    import_path: Path | None = None,
):
    if provider.capabilities.can_import_files:
        if import_path is None:
            # Fall back to the path stored on the connection itself (e.g. the
            # dashboard's one-click flow doesn't ask the user to re-type it).
            config = decrypt_config(connection.config_encrypted) if connection.config_encrypted else {}
            stored_path = config.get("path")
            if not stored_path:
                raise ValueError(f"{provider.key} requires an import_path to act as a source")
            import_path = Path(stored_path)
        yield from provider.import_from_path(connection, import_path)
    elif provider.capabilities.can_list and provider.capabilities.can_download:
        for ref in provider.list_sessions(connection, date_from, date_to):
            yield provider.download_session(connection, ref)
    else:
        raise NotSupportedByProvider(f"{provider.key} cannot act as a sync source")


def run_sync(
    db: Session,
    source_connection: ProviderConnection,
    destination_connection: ProviderConnection,
    sync_run_id: int,
    date_from: dt.datetime | None = None,
    date_to: dt.datetime | None = None,
    import_path: Path | None = None,
) -> dict:
    sync_run = db.get(SyncRun, sync_run_id)
    sync_run.status = "running"
    db.commit()

    source_provider = get_provider(source_connection.provider_key)
    destination_provider = get_provider(destination_connection.provider_key)

    if not destination_provider.capabilities.can_upload:
        raise NotSupportedByProvider(f"{destination_provider.key} cannot act as a sync destination")

    counts = {"uploaded": 0, "skipped_duplicate": 0, "needs_review": 0, "failed": 0}

    _log(db, sync_run_id, "info", f"Starting sync: {source_connection.provider_key} -> {destination_connection.provider_key}")

    try:
        for session in iter_source_sessions(source_provider, source_connection, date_from, date_to, import_path):
            _process_session(db, sync_run_id, destination_provider, destination_connection, session, counts)
        sync_run.status = "success" if counts["failed"] == 0 else "partial"
    except Exception as exc:
        sync_run.status = "failed"
        _log(db, sync_run_id, "error", f"Sync aborted while listing/importing source sessions: {exc}")
        raise
    finally:
        sync_run.finished_at = dt.datetime.now(dt.timezone.utc)
        sync_run.summary_json = counts
        db.commit()

    _log(db, sync_run_id, "info", f"Sync finished: {counts}")
    return counts


def _process_session(
    db: Session,
    sync_run_id: int,
    destination_provider: BaseProvider,
    destination_connection: ProviderConnection,
    session: NormalizedSession,
    counts: dict,
) -> None:
    dedup_key = compute_dedup_key(session.sport_type, session.start_time, session.duration_s)

    if find_exact_match(db, dedup_key, destination_connection.id):
        counts["skipped_duplicate"] += 1
        _log(db, sync_run_id, "info", f"Skipping already-synced session ({dedup_key})")
        return

    fuzzy_matches = find_fuzzy_matches(
        db, session.sport_type, session.start_time, session.duration_s, destination_connection.id
    )
    if fuzzy_matches:
        counts["needs_review"] += 1
        db.add(
            SyncLedgerEntry(
                dedup_key=dedup_key,
                sport_type=session.sport_type,
                start_time=session.start_time,
                duration_s=session.duration_s,
                distance_m=session.distance_m,
                source_provider_key=session.source_provider_key,
                source_external_id=session.source_external_id,
                destination_provider_key=destination_connection.provider_key,
                destination_connection_id=destination_connection.id,
                destination_external_id=None,
                sync_run_id=sync_run_id,
                status="needs_review",
                notes=f"Possible duplicate of ledger entries: {[m.id for m in fuzzy_matches]}",
            )
        )
        db.commit()
        _log(db, sync_run_id, "warning", f"Possible duplicate flagged for review ({dedup_key})")
        return

    try:
        external_id = destination_provider.upload_session(destination_connection, session)
        status = "uploaded"
        notes = None
        counts["uploaded"] += 1
        _log(db, sync_run_id, "info", f"Uploaded session ({dedup_key}) -> {destination_connection.provider_key}:{external_id}")
    except Exception as exc:
        external_id = None
        status = "failed"
        notes = str(exc)
        counts["failed"] += 1
        _log(db, sync_run_id, "error", f"Failed to upload session ({dedup_key}): {exc}")

    db.add(
        SyncLedgerEntry(
            dedup_key=dedup_key,
            sport_type=session.sport_type,
            start_time=session.start_time,
            duration_s=session.duration_s,
            distance_m=session.distance_m,
            source_provider_key=session.source_provider_key,
            source_external_id=session.source_external_id,
            destination_provider_key=destination_connection.provider_key,
            destination_connection_id=destination_connection.id,
            destination_external_id=external_id,
            sync_run_id=sync_run_id,
            status=status,
            notes=notes,
        )
    )
    db.commit()
