import datetime as dt

from sync_tool.core.dedup import compute_dedup_key, find_exact_match, find_fuzzy_matches
from sync_tool.storage.models import SyncLedgerEntry

START = dt.datetime(2024, 5, 1, 6, 30, 0, tzinfo=dt.timezone.utc)


def test_dedup_key_is_stable_for_identical_input():
    a = compute_dedup_key("running", START, 1800.0)
    b = compute_dedup_key("running", START, 1800.0)
    assert a == b


def test_dedup_key_tolerates_small_clock_drift():
    drifted = START + dt.timedelta(seconds=20)
    a = compute_dedup_key("running", START, 1800.0)
    b = compute_dedup_key("running", drifted, 1805.0)
    assert a == b


def test_dedup_key_differs_for_different_sport():
    a = compute_dedup_key("running", START, 1800.0)
    b = compute_dedup_key("cycling", START, 1800.0)
    assert a != b


def test_find_exact_match(db_session):
    entry = SyncLedgerEntry(
        dedup_key=compute_dedup_key("running", START, 1800.0),
        sport_type="running",
        start_time=START,
        duration_s=1800.0,
        distance_m=5000.0,
        source_provider_key="polar_file_import",
        source_external_id=None,
        destination_provider_key="garmin",
        destination_connection_id=1,
        destination_external_id="abc123",
        status="uploaded",
    )
    db_session.add(entry)
    db_session.commit()

    key = compute_dedup_key("running", START, 1800.0)
    assert find_exact_match(db_session, key, destination_connection_id=1) is not None
    assert find_exact_match(db_session, key, destination_connection_id=2) is None
    assert find_exact_match(db_session, "running:0:0", destination_connection_id=1) is None


def test_find_fuzzy_matches_within_tolerance(db_session):
    entry = SyncLedgerEntry(
        dedup_key=compute_dedup_key("running", START, 1800.0),
        sport_type="running",
        start_time=START,
        duration_s=1800.0,
        distance_m=5000.0,
        source_provider_key="polar_file_import",
        source_external_id=None,
        destination_provider_key="garmin",
        destination_connection_id=1,
        destination_external_id="abc123",
        status="uploaded",
    )
    db_session.add(entry)
    db_session.commit()

    close_start = START + dt.timedelta(minutes=3)
    matches = find_fuzzy_matches(db_session, "running", close_start, 1850.0, destination_connection_id=1)
    assert len(matches) == 1

    far_start = START + dt.timedelta(minutes=30)
    assert find_fuzzy_matches(db_session, "running", far_start, 1800.0, destination_connection_id=1) == []
