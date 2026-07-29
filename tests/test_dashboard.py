"""End-to-end smoke test for the dashboard's "connect both, click once" flow.

Runs against the real FastAPI app and its real (temp-dir) SQLite engine
(storage.db's global session_scope, the same one the BackgroundTasks-based
sync run uses) - Polar and Garmin are swapped for fakes via the provider
registry so no real network/login happens.
"""

import datetime as dt

import pytest
from fastapi.testclient import TestClient

from sync_tool.core.models import NormalizedSession
from sync_tool.providers.base import BaseProvider, ProviderCapabilities
from sync_tool.providers.polar_file_import import PolarFileImportProvider
from sync_tool.providers.registry import PROVIDERS
from sync_tool.storage.db import init_db, session_scope
from sync_tool.storage.models import ProviderConnection, SyncLedgerEntry
from sync_tool.web.app import app

START = dt.datetime(2024, 5, 1, 6, 30, 0, tzinfo=dt.timezone.utc)


class FakePolarProvider(BaseProvider):
    key = "polar_file_import"
    capabilities = ProviderCapabilities(can_import_files=True)

    def import_from_path(self, connection, path):
        yield NormalizedSession(
            sport_type="running",
            raw_sport_type="running",
            start_time=START,
            duration_s=1800.0,
            distance_m=5000.0,
            file_format="tcx",
            file_bytes=b"<tcx/>",
            source_provider_key="polar_file_import",
            source_external_id="dashboard-test",
        )


class FakeGarminProvider(BaseProvider):
    key = "garmin"
    capabilities = ProviderCapabilities(can_upload=True, requires_auth=False)
    uploaded: list = []

    def upload_session(self, connection, session):
        FakeGarminProvider.uploaded.append(session)
        return "ext-1"


@pytest.fixture(autouse=True)
def _isolated_app_state(monkeypatch):
    init_db()
    monkeypatch.setitem(PROVIDERS, "polar_file_import", FakePolarProvider)
    monkeypatch.setitem(PROVIDERS, "garmin", FakeGarminProvider)
    FakeGarminProvider.uploaded.clear()
    with session_scope() as db:
        db.query(SyncLedgerEntry).delete()
        db.query(ProviderConnection).delete()
    yield


def test_connecting_polar_without_a_path_fails_immediately_with_clear_error(monkeypatch):
    """Reproduces the real bug report: clicking "Verbinden" with an empty
    path field used to silently create a connection that only failed later,
    confusingly, at sync time. It should now be rejected up front.

    Uses the real PolarFileImportProvider (not the fake) since validate_config
    is pure path-string logic, no network/auth involved.
    """
    monkeypatch.setitem(PROVIDERS, "polar_file_import", PolarFileImportProvider)
    client = TestClient(app)

    resp = client.post(
        "/connections",
        data={
            "provider_key": "polar_file_import",
            "display_name": "Polar Flow",
            "path": "",
            "origin": "dashboard",
        },
        follow_redirects=False,
    )

    assert resp.status_code == 400
    assert "Pfad" in resp.text  # the validation error, rendered back on the dashboard

    with session_scope() as db:
        assert db.query(ProviderConnection).count() == 0


def test_dashboard_prompts_to_connect_when_nothing_connected():
    client = TestClient(app)
    resp = client.get("/")
    assert resp.status_code == 200
    assert "Polar verbinden" in resp.text
    assert "Garmin verbinden" in resp.text
    assert "Erst beide Verbindungen" in resp.text


def test_full_dashboard_flow_connects_and_transfers_history(tmp_path):
    client = TestClient(app)

    resp = client.post(
        "/connections",
        data={"provider_key": "polar_file_import", "display_name": "Polar Flow", "path": str(tmp_path)},
        follow_redirects=False,
    )
    assert resp.status_code == 303

    resp = client.post(
        "/connections",
        data={
            "provider_key": "garmin",
            "display_name": "Garmin Connect",
            "email": "test@example.com",
            "password": "secret",
        },
        follow_redirects=False,
    )
    assert resp.status_code == 303

    resp = client.get("/")
    assert "Historie von Polar zu Garmin übertragen" in resp.text
    assert "Polar verbinden" not in resp.text  # now shown as connected, not a connect form

    resp = client.post("/dashboard/sync", follow_redirects=True)
    assert resp.status_code == 200
    assert "/sync/" in str(resp.url)

    assert len(FakeGarminProvider.uploaded) == 1
    assert FakeGarminProvider.uploaded[0].source_external_id == "dashboard-test"

    with session_scope() as db:
        ledger = db.query(SyncLedgerEntry).all()
        assert len(ledger) == 1
        assert ledger[0].status == "uploaded"
        assert ledger[0].source_provider_key == "polar_file_import"
        assert ledger[0].destination_provider_key == "garmin"
