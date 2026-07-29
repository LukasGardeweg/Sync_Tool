from __future__ import annotations

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from sync_tool.providers.exceptions import AuthenticationError, MfaRequiredError
from sync_tool.providers.garmin import GarminProvider
from sync_tool.providers.registry import PROVIDERS, get_provider
from sync_tool.storage.crypto import encrypt_config
from sync_tool.storage.db import get_db
from sync_tool.storage.models import ProviderConnection
from sync_tool.web.templates import templates

router = APIRouter(prefix="/connections", tags=["connections"])

# UI-only metadata: which form fields a provider's connection setup needs.
# Not part of the core Provider interface - purely presentational.
PROVIDER_LABELS = {
    "polar_file_import": "Polar Flow (Datei-Import)",
    "garmin": "Garmin Connect",
}
PROVIDER_FORM_FIELDS = {
    "polar_file_import": [("path", "Pfad zu Export-Ordner oder .zip", "text")],
    "garmin": [("email", "E-Mail", "email"), ("password", "Passwort", "password")],
}


def _base_context(db: Session) -> dict:
    provider_keys = sorted(PROVIDERS)
    return {
        "connections": db.query(ProviderConnection).order_by(ProviderConnection.created_at).all(),
        "provider_keys": provider_keys,
        "provider_labels": PROVIDER_LABELS,
        "fields": PROVIDER_FORM_FIELDS.get(provider_keys[0], []) if provider_keys else [],
    }


@router.get("")
def list_connections(request: Request, db: Session = Depends(get_db)):
    return templates.TemplateResponse(request, "connections.html", _base_context(db))


@router.get("/new")
def new_connection_form(request: Request, provider_key: str):
    return templates.TemplateResponse(
        request,
        "_partials/connection_form_fields.html",
        {
            "provider_key": provider_key,
            "fields": PROVIDER_FORM_FIELDS.get(provider_key, []),
        },
    )


def _error_response(request: Request, db: Session, origin: str | None, error: str, status_code: int = 400):
    if origin == "dashboard":
        # Deferred import avoids a circular import (dashboard imports this module).
        from sync_tool.web.routers.dashboard import build_dashboard_context

        return templates.TemplateResponse(
            request, "dashboard.html", {**build_dashboard_context(db), "error": error}, status_code=status_code
        )
    return templates.TemplateResponse(
        request, "connections.html", {**_base_context(db), "error": error}, status_code=status_code
    )


@router.post("")
async def create_connection(request: Request, db: Session = Depends(get_db)):
    form = await request.form()
    provider_key = form.get("provider_key")
    display_name = form.get("display_name") or PROVIDER_LABELS.get(provider_key, provider_key)
    origin = form.get("origin")

    if provider_key not in PROVIDERS:
        return _error_response(request, db, origin, f"Unbekannter Provider: {provider_key}")

    field_names = [name for name, _label, _kind in PROVIDER_FORM_FIELDS.get(provider_key, [])]
    config = {name: form.get(name, "") for name in field_names}

    provider = get_provider(provider_key)
    try:
        provider.validate_config(config)
    except ValueError as exc:
        return _error_response(request, db, origin, str(exc))

    connection = ProviderConnection(
        provider_key=provider_key,
        display_name=display_name,
        config_encrypted=encrypt_config(config),
    )
    db.add(connection)
    db.flush()  # assigns connection.id without ending the request-scoped transaction

    if provider.capabilities.requires_auth:
        try:
            provider.authenticate(connection)
        except MfaRequiredError:
            db.commit()
            return RedirectResponse(f"/connections/{connection.id}/mfa", status_code=303)
        except AuthenticationError as exc:
            db.rollback()
            return _error_response(request, db, origin, f"Verbindung fehlgeschlagen: {exc}")

    return RedirectResponse("/", status_code=303)


@router.get("/{connection_id}/mfa")
def mfa_form(request: Request, connection_id: int, db: Session = Depends(get_db)):
    connection = db.get(ProviderConnection, connection_id)
    return templates.TemplateResponse(request, "connection_mfa.html", {"connection": connection})


@router.post("/{connection_id}/mfa")
def submit_mfa(request: Request, connection_id: int, code: str = Form(...), db: Session = Depends(get_db)):
    connection = db.get(ProviderConnection, connection_id)
    provider = get_provider(connection.provider_key)
    if not isinstance(provider, GarminProvider):
        return RedirectResponse("/", status_code=303)

    try:
        provider.complete_mfa(connection, code)
    except AuthenticationError as exc:
        return templates.TemplateResponse(
            request, "connection_mfa.html", {"connection": connection, "error": str(exc)}, status_code=400
        )

    return RedirectResponse("/", status_code=303)


@router.post("/{connection_id}/delete")
def delete_connection(connection_id: int, db: Session = Depends(get_db)):
    connection = db.get(ProviderConnection, connection_id)
    if connection is not None:
        db.delete(connection)
    return RedirectResponse("/", status_code=303)
