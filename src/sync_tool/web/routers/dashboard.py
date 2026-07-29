"""The default landing page: a guided "connect both, click once" flow for
the common case (Polar historical file-import -> Garmin upload). The more
flexible /connections and /sync/new pages still exist underneath for
anything the dashboard doesn't cover (e.g. a future third provider).
"""

from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from sync_tool.storage.crypto import decrypt_config
from sync_tool.storage.db import get_db
from sync_tool.storage.models import ProviderConnection, SyncRun
from sync_tool.web.routers.connections import PROVIDER_FORM_FIELDS
from sync_tool.web.routers.sync import start_sync_run
from sync_tool.web.templates import templates

router = APIRouter(tags=["dashboard"])

POLAR_KEY = "polar_file_import"
GARMIN_KEY = "garmin"


def _first_connection(db: Session, provider_key: str) -> ProviderConnection | None:
    return (
        db.query(ProviderConnection)
        .filter_by(provider_key=provider_key)
        .order_by(ProviderConnection.created_at)
        .first()
    )


def build_dashboard_context(db: Session) -> dict:
    polar = _first_connection(db, POLAR_KEY)
    garmin = _first_connection(db, GARMIN_KEY)
    polar_path = None
    if polar is not None and polar.config_encrypted:
        polar_path = decrypt_config(polar.config_encrypted).get("path")

    recent_runs = db.query(SyncRun).order_by(SyncRun.started_at.desc()).limit(3).all()

    return {
        "polar": polar,
        "polar_path": polar_path,
        "garmin": garmin,
        "polar_fields": PROVIDER_FORM_FIELDS[POLAR_KEY],
        "garmin_fields": PROVIDER_FORM_FIELDS[GARMIN_KEY],
        "recent_runs": recent_runs,
    }


@router.get("/")
def dashboard(request: Request, db: Session = Depends(get_db)):
    return templates.TemplateResponse(request, "dashboard.html", build_dashboard_context(db))


@router.post("/dashboard/sync")
def transfer_history(request: Request, background_tasks: BackgroundTasks, db: Session = Depends(get_db)):
    polar = _first_connection(db, POLAR_KEY)
    garmin = _first_connection(db, GARMIN_KEY)
    if polar is None or garmin is None:
        return RedirectResponse("/", status_code=303)

    run_id = start_sync_run(db, background_tasks, polar.id, garmin.id)
    return RedirectResponse(f"/sync/{run_id}", status_code=303)
