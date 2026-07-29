import datetime as dt
from pathlib import Path

from sync_tool.providers.polar_file_import import PolarFileImportProvider

FIXTURES = Path(__file__).parent / "fixtures"


def test_imports_tcx_and_gpx_from_folder():
    provider = PolarFileImportProvider()
    sessions = list(provider.import_from_path(None, FIXTURES))

    by_format = {s.file_format: s for s in sessions}
    assert set(by_format) == {"tcx", "gpx"}

    run = by_format["tcx"]
    assert run.sport_type == "running"
    assert run.duration_s == 1800.0
    assert run.distance_m == 5000.0

    ride = by_format["gpx"]
    assert ride.sport_type == "cycling"
    assert ride.duration_s == 1800.0
    assert ride.distance_m is not None


def test_import_from_zip(tmp_path):
    import zipfile

    zip_path = tmp_path / "export.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.write(FIXTURES / "sample_run.tcx", "sample_run.tcx")
        zf.write(FIXTURES / "sample_ride.gpx", "sample_ride.gpx")

    provider = PolarFileImportProvider()
    sessions = list(provider.import_from_path(None, zip_path))
    assert len(sessions) == 2


def test_skips_unparsable_file_without_aborting(tmp_path):
    (tmp_path / "broken.tcx").write_text("not xml at all", encoding="utf-8")
    good = FIXTURES / "sample_run.tcx"
    (tmp_path / "sample_run.tcx").write_bytes(good.read_bytes())

    provider = PolarFileImportProvider()
    sessions = list(provider.import_from_path(None, tmp_path))

    assert len(sessions) == 1
    assert sessions[0].sport_type == "running"


def test_imports_training_session_from_gdpr_json_export(tmp_path):
    fixture = FIXTURES / "training-session_sample.json"
    (tmp_path / fixture.name).write_bytes(fixture.read_bytes())

    provider = PolarFileImportProvider()
    sessions = list(provider.import_from_path(None, tmp_path))

    assert len(sessions) == 1
    session = sessions[0]
    assert session.sport_type == "running"
    assert session.raw_sport_type == "Laufen"
    assert session.file_format == "tcx"
    assert session.duration_s == 1800.0
    assert session.distance_m == 5000.0
    # startTime is local (07:15) with a +60min timezoneOffsetMinutes -> UTC 06:15
    assert session.start_time == dt.datetime(2022, 3, 10, 6, 15, tzinfo=dt.timezone.utc)
    assert b"<HeartRateBpm>" in session.file_bytes
    assert b"<LatitudeDegrees>50.001</LatitudeDegrees>" in session.file_bytes


def test_ignores_non_training_session_json_files(tmp_path):
    # activity-*.json is Polar's daily step/activity data, not a workout -
    # the importer must not try to parse it as a session.
    (tmp_path / "activity-2022-03-10-abc123.json").write_text('{"summary": {}}', encoding="utf-8")
    fixture = FIXTURES / "training-session_sample.json"
    (tmp_path / fixture.name).write_bytes(fixture.read_bytes())

    provider = PolarFileImportProvider()
    sessions = list(provider.import_from_path(None, tmp_path))

    assert len(sessions) == 1
    assert sessions[0].file_format == "tcx"
