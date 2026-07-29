import datetime as dt
from pathlib import Path

import pytest

from sync_tool.core import sync_engine
from sync_tool.core.models import NormalizedSession
from sync_tool.providers.base import BaseProvider, ProviderCapabilities
from sync_tool.storage.crypto import encrypt_config
from sync_tool.storage.models import ProviderConnection, SyncLedgerEntry, SyncRun

START = dt.datetime(2024, 5, 1, 6, 30, 0, tzinfo=dt.timezone.utc)


def _session(sport_type="running", start=START, source_id="a"):
    return NormalizedSession(
        sport_type=sport_type,
        raw_sport_type=sport_type,
        start_time=start,
        duration_s=1800.0,
        distance_m=5000.0,
        file_format="tcx",
        file_bytes=b"<tcx/>",
        source_provider_key="fake_source",
        source_external_id=source_id,
    )


class FakeSourceProvider(BaseProvider):
    key = "fake_source"
    capabilities = ProviderCapabilities(can_import_files=True)

    def __init__(self, sessions):
        self._sessions = sessions
        self.received_path = None

    def import_from_path(self, connection, path):
        self.received_path = path
        yield from self._sessions


class FakeDestinationProvider(BaseProvider):
    key = "fake_destination"
    capabilities = ProviderCapabilities(can_upload=True, requires_auth=True)

    def __init__(self, fail_on=()):
        self.uploaded = []
        self._fail_on = set(fail_on)

    def upload_session(self, connection, session):
        if session.source_external_id in self._fail_on:
            raise RuntimeError("simulated upload failure")
        self.uploaded.append(session)
        return f"ext-{len(self.uploaded)}"


@pytest.fixture()
def connections(db_session):
    source = ProviderConnection(provider_key="fake_source", display_name="src", config_encrypted=b"")
    destination = ProviderConnection(provider_key="fake_destination", display_name="dst", config_encrypted=b"")
    db_session.add_all([source, destination])
    db_session.commit()
    return source, destination


def _make_run(db_session, source, destination):
    run = SyncRun(source_connection_id=source.id, destination_connection_id=destination.id)
    db_session.add(run)
    db_session.commit()
    return run


def _run_sync(db_session, source, destination, run_id):
    return sync_engine.run_sync(db_session, source, destination, run_id, import_path="unused")


def test_run_sync_uploads_and_dedupes_on_rerun(db_session, connections, monkeypatch):
    source, destination = connections
    sessions = [_session(source_id="a"), _session(source_id="b", start=START + dt.timedelta(hours=1))]
    source_provider = FakeSourceProvider(sessions)
    destination_provider = FakeDestinationProvider()

    monkeypatch.setattr(
        sync_engine,
        "get_provider",
        lambda key: {"fake_source": source_provider, "fake_destination": destination_provider}[key],
    )

    run1 = _make_run(db_session, source, destination)
    counts1 = _run_sync(db_session, source, destination, run1.id)
    assert counts1 == {"uploaded": 2, "skipped_duplicate": 0, "needs_review": 0, "failed": 0}
    assert len(destination_provider.uploaded) == 2
    assert run1.status == "success"

    run2 = _make_run(db_session, source, destination)
    counts2 = _run_sync(db_session, source, destination, run2.id)
    assert counts2 == {"uploaded": 0, "skipped_duplicate": 2, "needs_review": 0, "failed": 0}
    assert len(destination_provider.uploaded) == 2  # no new uploads on re-run

    ledger_rows = db_session.query(SyncLedgerEntry).all()
    assert len(ledger_rows) == 2
    assert all(row.status == "uploaded" for row in ledger_rows)


def test_run_sync_records_failed_upload_without_aborting(db_session, connections, monkeypatch):
    source, destination = connections
    sessions = [_session(source_id="a"), _session(source_id="b", start=START + dt.timedelta(hours=1))]
    source_provider = FakeSourceProvider(sessions)
    destination_provider = FakeDestinationProvider(fail_on={"a"})

    monkeypatch.setattr(
        sync_engine,
        "get_provider",
        lambda key: {"fake_source": source_provider, "fake_destination": destination_provider}[key],
    )

    run = _make_run(db_session, source, destination)
    counts = _run_sync(db_session, source, destination, run.id)

    assert counts == {"uploaded": 1, "skipped_duplicate": 0, "needs_review": 0, "failed": 1}
    assert run.status == "partial"

    failed_entries = db_session.query(SyncLedgerEntry).filter_by(status="failed").all()
    assert len(failed_entries) == 1
    assert "simulated upload failure" in failed_entries[0].notes


def test_run_sync_falls_back_to_connection_config_path_when_not_given(db_session, monkeypatch):
    source = ProviderConnection(
        provider_key="fake_source",
        display_name="src",
        config_encrypted=encrypt_config({"path": "C:/some/polar/export"}),
    )
    destination = ProviderConnection(provider_key="fake_destination", display_name="dst", config_encrypted=b"")
    db_session.add_all([source, destination])
    db_session.commit()

    source_provider = FakeSourceProvider([_session(source_id="a")])
    destination_provider = FakeDestinationProvider()

    monkeypatch.setattr(
        sync_engine,
        "get_provider",
        lambda key: {"fake_source": source_provider, "fake_destination": destination_provider}[key],
    )

    run = _make_run(db_session, source, destination)
    # Note: no import_path passed here, unlike _run_sync() - this is the point of the test.
    counts = sync_engine.run_sync(db_session, source, destination, run.id)

    assert counts == {"uploaded": 1, "skipped_duplicate": 0, "needs_review": 0, "failed": 0}
    assert source_provider.received_path == Path("C:/some/polar/export")
