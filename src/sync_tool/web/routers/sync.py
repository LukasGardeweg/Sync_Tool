from __future__ import annotations

import datetime as dt
import logging

from fastapi import APIRouter, BackgroundTasks, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from sync_tool.core.sync_engine import run_sync
from sync_tool.providers.registry import get_provider
from sync_tool.storage.db import get_db, session_scope
from sync_tool.storage.models import ProviderConnection, SyncLogEntry, SyncRun
from sync_tool.web.templates import templates

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/sync", tags=["sync"])

_TERMINAL_STATUSES = {"success", "partial", "failed"}


def _connection_choices(db: Session):
    connections = db.query(ProviderConnection).order_by(ProviderConnection.display_name).all()
    sources, destinations = [], []
    for connection in connections:
        provider = get_provider(connection.provider_key)
        caps = provider.capabilities
        if caps.can_import_files or (caps.can_list and caps.can_download):
            sources.append(connection)
        if caps.can_upload:
            destinations.append(connection)
    return sources, destinations


@router.get("/new")
def new_sync_form(request: Request, db: Session = Depends(get_db)):
    sources, destinations = _connection_choices(db)
    return templates.TemplateResponse(request, "sync_new.html", {"sources": sources, "destinations": destinations})


def start_sync_run(
    db: Session,
    background_tasks: BackgroundTasks,
    source_connection_id: int,
    destination_connection_id: int,
    date_from: dt.datetime | None = None,
    date_to: dt.datetime | None = None,
    import_path: str | None = None,
) -> int:
    """Create a SyncRun row and schedule it to run in the background.

    Shared by the manual /sync/new form and the dashboard's one-click
    "transfer history" button - both just need different ways of picking
    source_connection_id/destination_connection_id/import_path.
    """
    run = SyncRun(
        source_connection_id=source_connection_id,
        destination_connection_id=destination_connection_id,
        date_from=date_from,
        date_to=date_to,
    )
    db.add(run)
    db.flush()
    run_id = run.id
    db.commit()

    background_tasks.add_task(
        _run_sync_background,
        run_id,
        source_connection_id,
        destination_connection_id,
        date_from,
        date_to,
        import_path,
    )
    return run_id


@router.post("/new")
def create_sync_run(
    request: Request,
    background_tasks: BackgroundTasks,
    source_connection_id: int = Form(...),
    destination_connection_id: int = Form(...),
    date_from: str = Form(""),
    date_to: str = Form(""),
    import_path: str = Form(""),
    db: Session = Depends(get_db),
):
    parsed_from = dt.datetime.fromisoformat(date_from).replace(tzinfo=dt.timezone.utc) if date_from else None
    parsed_to = dt.datetime.fromisoformat(date_to).replace(tzinfo=dt.timezone.utc) if date_to else None

    run_id = start_sync_run(
        db,
        background_tasks,
        source_connection_id,
        destination_connection_id,
        parsed_from,
        parsed_to,
        import_path or None,
    )

    return RedirectResponse(f"/sync/{run_id}", status_code=303)


def _run_sync_background(
    run_id: int,
    source_connection_id: int,
    destination_connection_id: int,
    date_from: dt.datetime | None,
    date_to: dt.datetime | None,
    import_path: str | None,
) -> None:
    with session_scope() as db:
        source_connection = db.get(ProviderConnection, source_connection_id)
        destination_connection = db.get(ProviderConnection, destination_connection_id)
        try:
            run_sync(
                db,
                source_connection,
                destination_connection,
                run_id,
                date_from=date_from,
                date_to=date_to,
                import_path=import_path,
            )
        except Exception:
            logger.exception("Sync run %s failed unexpectedly", run_id)


@router.get("/history")
def sync_history(request: Request, db: Session = Depends(get_db)):
    runs = db.query(SyncRun).order_by(SyncRun.started_at.desc()).all()
    connections = {c.id: c for c in db.query(ProviderConnection).all()}
    return templates.TemplateResponse(request, "sync_history.html", {"runs": runs, "connections": connections})


@router.get("/{run_id}")
def sync_status(request: Request, run_id: int, db: Session = Depends(get_db)):
    run = db.get(SyncRun, run_id)
    source = db.get(ProviderConnection, run.source_connection_id)
    destination = db.get(ProviderConnection, run.destination_connection_id)
    entries = db.query(SyncLogEntry).filter_by(sync_run_id=run_id).order_by(SyncLogEntry.timestamp).all()
    return templates.TemplateResponse(
        request,
        "sync_status.html",
        {
            "run": run,
            "source": source,
            "destination": destination,
            "entries": entries,
            "is_terminal": run.status in _TERMINAL_STATUSES,
        },
    )


@router.get("/{run_id}/log-partial")
def sync_log_partial(request: Request, run_id: int, db: Session = Depends(get_db)):
    run = db.get(SyncRun, run_id)
    entries = db.query(SyncLogEntry).filter_by(sync_run_id=run_id).order_by(SyncLogEntry.timestamp).all()
    return templates.TemplateResponse(
        request,
        "_partials/log_tail.html",
        {"run": run, "entries": entries, "is_terminal": run.status in _TERMINAL_STATUSES},
    )
