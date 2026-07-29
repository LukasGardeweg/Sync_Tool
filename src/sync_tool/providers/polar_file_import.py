"""Polar historical-data source: import a folder or ZIP of exported session
files (Polar's GDPR full-account export, or manual per-session exports from
the Polar Flow web UI).

Polar AccessLink (the official API) only exposes ~90 days of history, so it
cannot backfill old sessions - the bulk/manual export is the only realistic
path for that, which makes this provider file-based rather than API-based.
The export's exact folder layout and format mix has been reported to vary by
account/device era, so parsing here is deliberately defensive: a broken/
unrecognized file is skipped and logged rather than aborting the whole
import. Two shapes are supported:

- Manual per-session exports from the Polar Flow web UI: individual
  .tcx/.gpx/(rarely).fit files, parsed as-is.
- The GDPR full-account export ("Request your data" in Polar Flow account
  settings): a ZIP full of JSON files, of which only the ones named
  training-session_*.json are actual workouts (activity-*.json is daily
  step/activity data, not a session, and is ignored). These have no
  ready-made TCX/GPX/FIT payload, so one is synthesized in-memory from the
  JSON's per-second sample series (heart rate/cadence/distance/altitude) and
  GPS route, which are numbered pointwise (see _build_tcx_from_exercise).
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import math
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from collections.abc import Iterable, Iterator
from pathlib import Path

import gpxpy
import tcxparser
from fitparse import FitFile

from sync_tool.core.models import NormalizedSession
from sync_tool.core.sport_types import normalize_sport_type
from sync_tool.providers.base import BaseProvider, ProviderCapabilities
from sync_tool.providers.registry import register_provider
from sync_tool.storage.models import ProviderConnection

logger = logging.getLogger(__name__)

_SUPPORTED_SUFFIXES = {".tcx", ".gpx", ".fit"}
_TRAINING_SESSION_PREFIX = "training-session_"

_TCX_NS = "http://www.garmin.com/xmlschemas/TrainingCenterDatabase/v2"
# TCX's Activity/@Sport enum only knows these three - anything else (walking,
# strength training, ...) is uploaded as "Other" and loses that distinction.
_TCX_SPORT_BY_TYPE = {"running": "Running", "cycling": "Biking"}


def _parse_tcx(path: Path) -> NormalizedSession:
    tcx = tcxparser.TCXParser(str(path))
    start_time = dt.datetime.fromisoformat(tcx.started_at.replace("Z", "+00:00"))
    return NormalizedSession(
        sport_type=normalize_sport_type("polar", tcx.activity_type),
        raw_sport_type=tcx.activity_type,
        start_time=start_time,
        duration_s=float(tcx.duration or 0.0),
        distance_m=float(tcx.distance) if tcx.distance else None,
        file_format="tcx",
        file_bytes=path.read_bytes(),
        source_provider_key="polar",
        source_external_id=None,
        raw_metadata={"filename": path.name},
    )


def _parse_gpx(path: Path) -> NormalizedSession:
    with path.open("r", encoding="utf-8") as f:
        gpx = gpxpy.parse(f)

    start_time, _end_time = gpx.get_time_bounds()
    if start_time is None:
        raise ValueError("GPX file has no track point timestamps")
    if start_time.tzinfo is None:
        start_time = start_time.replace(tzinfo=dt.timezone.utc)

    duration_s = gpx.get_duration() or 0.0
    distance_m = gpx.length_3d() or gpx.length_2d() or None
    raw_sport_type = None
    if gpx.tracks:
        raw_sport_type = gpx.tracks[0].type

    return NormalizedSession(
        sport_type=normalize_sport_type("polar", raw_sport_type),
        raw_sport_type=raw_sport_type,
        start_time=start_time,
        duration_s=float(duration_s),
        distance_m=float(distance_m) if distance_m else None,
        file_format="gpx",
        file_bytes=path.read_bytes(),
        source_provider_key="polar",
        source_external_id=None,
        raw_metadata={"filename": path.name},
    )


def _parse_fit(path: Path) -> NormalizedSession:
    fitfile = FitFile(str(path))
    session_msg = next(iter(fitfile.get_messages("session")), None)
    if session_msg is None:
        raise ValueError("FIT file has no session message")

    fields = {f.name: f.value for f in session_msg}
    start_time = fields.get("start_time")
    if start_time is None:
        raise ValueError("FIT session message has no start_time")
    if start_time.tzinfo is None:
        start_time = start_time.replace(tzinfo=dt.timezone.utc)
    raw_sport_type = fields.get("sport")
    raw_sport_type = str(raw_sport_type) if raw_sport_type is not None else None

    return NormalizedSession(
        sport_type=normalize_sport_type("polar", raw_sport_type),
        raw_sport_type=raw_sport_type,
        start_time=start_time,
        duration_s=float(fields.get("total_elapsed_time") or 0.0),
        distance_m=float(fields["total_distance"]) if fields.get("total_distance") else None,
        file_format="fit",
        file_bytes=path.read_bytes(),
        source_provider_key="polar",
        source_external_id=None,
        raw_metadata={"filename": path.name},
    )


_PARSERS = {".tcx": _parse_tcx, ".gpx": _parse_gpx, ".fit": _parse_fit}


def _iso_z(t: dt.datetime) -> str:
    return t.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _local_to_utc(local_iso: str, tz_offset_minutes: float) -> dt.datetime:
    local = dt.datetime.fromisoformat(local_iso)
    return (local - dt.timedelta(minutes=tz_offset_minutes)).replace(tzinfo=dt.timezone.utc)


def _finite_float(value: object) -> float | None:
    """Polar's export represents unavailable sensor readings (e.g. no HR
    signal lock yet) as the literal string "NaN" rather than omitting the
    value, so a plain float()/int() cast blows up on real data - this
    normalizes any non-finite or unparsable value to None instead."""
    try:
        f = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _build_tcx_from_exercise(exercise: dict, start_time: dt.datetime, sport_type: str) -> bytes:
    """Synthesizes a minimal-but-valid TCX activity from one "exercise" of a
    training-session_*.json export. Trackpoints are built pointwise: Polar's
    per-second sample series (heart rate/cadence/distance/altitude) and its
    GPS route both turn out to be recorded at the same 1s cadence and count
    in this export format, so index i of each series is treated as the same
    instant rather than aligned by timestamp.
    """
    ET.register_namespace("", _TCX_NS)
    root = ET.Element(f"{{{_TCX_NS}}}TrainingCenterDatabase")
    activities = ET.SubElement(root, f"{{{_TCX_NS}}}Activities")
    activity = ET.SubElement(
        activities, f"{{{_TCX_NS}}}Activity", Sport=_TCX_SPORT_BY_TYPE.get(sport_type, "Other")
    )
    ET.SubElement(activity, f"{{{_TCX_NS}}}Id").text = _iso_z(start_time)

    lap = ET.SubElement(activity, f"{{{_TCX_NS}}}Lap", StartTime=_iso_z(start_time))
    duration_s = _finite_float(exercise.get("durationMillis")) or 0.0
    ET.SubElement(lap, f"{{{_TCX_NS}}}TotalTimeSeconds").text = str(duration_s / 1000)
    ET.SubElement(lap, f"{{{_TCX_NS}}}DistanceMeters").text = str(_finite_float(exercise.get("distanceMeters")) or 0.0)
    ET.SubElement(lap, f"{{{_TCX_NS}}}Calories").text = str(int(_finite_float(exercise.get("calories")) or 0))
    hr_avg = _finite_float(exercise.get("hrAvg"))
    hr_max = _finite_float(exercise.get("hrMax"))
    if hr_avg is not None:
        avg_el = ET.SubElement(lap, f"{{{_TCX_NS}}}AverageHeartRateBpm")
        ET.SubElement(avg_el, f"{{{_TCX_NS}}}Value").text = str(int(hr_avg))
    if hr_max is not None:
        max_el = ET.SubElement(lap, f"{{{_TCX_NS}}}MaximumHeartRateBpm")
        ET.SubElement(max_el, f"{{{_TCX_NS}}}Value").text = str(int(hr_max))
    ET.SubElement(lap, f"{{{_TCX_NS}}}Intensity").text = "Active"
    ET.SubElement(lap, f"{{{_TCX_NS}}}TriggerMethod").text = "Manual"

    samples = {s["type"]: s.get("values", []) for s in exercise.get("samples", {}).get("samples", [])}
    waypoints = exercise.get("routes", {}).get("route", {}).get("wayPoints", [])
    hr_values = samples.get("HEART_RATE", [])
    cadence_values = samples.get("CADENCE", []) if sport_type == "cycling" else []
    distance_values = samples.get("DISTANCE", [])
    altitude_values = samples.get("ALTITUDE", [])

    n_points = max(len(waypoints), len(hr_values), len(distance_values), len(altitude_values))
    if n_points:
        track = ET.SubElement(lap, f"{{{_TCX_NS}}}Track")
        for i in range(n_points):
            wp = waypoints[i] if i < len(waypoints) else None
            wp_lat = _finite_float(wp.get("latitude")) if wp is not None else None
            wp_lon = _finite_float(wp.get("longitude")) if wp is not None else None
            # The very first waypoint omits elapsedMillis rather than writing 0.
            elapsed_ms = wp.get("elapsedMillis", 0) if wp is not None else (i + 1) * 1000
            tp = ET.SubElement(track, f"{{{_TCX_NS}}}Trackpoint")
            ET.SubElement(tp, f"{{{_TCX_NS}}}Time").text = _iso_z(
                start_time + dt.timedelta(milliseconds=elapsed_ms)
            )
            wp_alt = _finite_float(wp.get("altitude")) if wp is not None else None
            if wp_lat is not None and wp_lon is not None:
                pos = ET.SubElement(tp, f"{{{_TCX_NS}}}Position")
                ET.SubElement(pos, f"{{{_TCX_NS}}}LatitudeDegrees").text = str(wp_lat)
                ET.SubElement(pos, f"{{{_TCX_NS}}}LongitudeDegrees").text = str(wp_lon)
                if wp_alt is not None:
                    ET.SubElement(tp, f"{{{_TCX_NS}}}AltitudeMeters").text = str(wp_alt)
            elif i < len(altitude_values) and (alt := _finite_float(altitude_values[i])) is not None:
                ET.SubElement(tp, f"{{{_TCX_NS}}}AltitudeMeters").text = str(alt)
            if i < len(distance_values) and (distv := _finite_float(distance_values[i])) is not None:
                ET.SubElement(tp, f"{{{_TCX_NS}}}DistanceMeters").text = str(distv)
            if i < len(hr_values) and (hrv := _finite_float(hr_values[i])):
                hr_el = ET.SubElement(tp, f"{{{_TCX_NS}}}HeartRateBpm")
                ET.SubElement(hr_el, f"{{{_TCX_NS}}}Value").text = str(int(hrv))
            if i < len(cadence_values) and (cadv := _finite_float(cadence_values[i])):
                ET.SubElement(tp, f"{{{_TCX_NS}}}Cadence").text = str(int(cadv))

    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _parse_training_session_json(path: Path) -> list[NormalizedSession]:
    data = json.loads(path.read_text(encoding="utf-8"))
    raw_sport_type = data.get("name")
    sport_type = normalize_sport_type("polar", raw_sport_type)

    sessions = []
    for exercise in data.get("exercises", []):
        start_time = _local_to_utc(exercise["startTime"], exercise.get("timezoneOffsetMinutes", 0))
        tcx_bytes = _build_tcx_from_exercise(exercise, start_time, sport_type)
        sessions.append(
            NormalizedSession(
                sport_type=sport_type,
                raw_sport_type=raw_sport_type,
                start_time=start_time,
                duration_s=(_finite_float(exercise.get("durationMillis")) or 0.0) / 1000,
                distance_m=_finite_float(exercise.get("distanceMeters")),
                file_format="tcx",
                file_bytes=tcx_bytes,
                source_provider_key="polar",
                source_external_id=str(exercise.get("identifier", {}).get("id") or "") or None,
                raw_metadata={"filename": path.name, "polar_sport_id": exercise.get("sport", {}).get("id")},
            )
        )
    return sessions


def _iter_session_files(root: Path) -> Iterator[Path]:
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        suffix = path.suffix.lower()
        if suffix in _SUPPORTED_SUFFIXES:
            yield path
        elif suffix == ".json" and path.name.startswith(_TRAINING_SESSION_PREFIX):
            yield path


@register_provider("polar_file_import")
class PolarFileImportProvider(BaseProvider):
    key = "polar_file_import"
    capabilities = ProviderCapabilities(can_import_files=True)

    def validate_config(self, config: dict) -> None:
        raw_path = (config.get("path") or "").strip()
        if not raw_path:
            raise ValueError("Bitte einen Pfad zum Polar-Export-Ordner oder zur .zip-Datei angeben.")
        path = Path(raw_path)
        if not path.exists():
            raise ValueError(f"Pfad nicht gefunden: {raw_path}")
        if path.is_file() and path.suffix.lower() != ".zip":
            raise ValueError(f"Erwarte einen Ordner oder eine .zip-Datei, nicht: {raw_path}")

    def import_from_path(self, connection: ProviderConnection, path: Path) -> Iterable[NormalizedSession]:
        path = Path(path)
        if path.is_file() and path.suffix.lower() == ".zip":
            with tempfile.TemporaryDirectory(prefix="polar_export_") as tmp:
                tmp_path = Path(tmp)
                with zipfile.ZipFile(path) as zf:
                    zf.extractall(tmp_path)
                yield from self._import_from_dir(tmp_path)
        elif path.is_dir():
            yield from self._import_from_dir(path)
        else:
            raise ValueError(f"Expected a folder or .zip file, got: {path}")

    def _import_from_dir(self, root: Path) -> Iterator[NormalizedSession]:
        for file_path in _iter_session_files(root):
            suffix = file_path.suffix.lower()
            try:
                if suffix == ".json":
                    yield from _parse_training_session_json(file_path)
                else:
                    yield _PARSERS[suffix](file_path)
            except Exception:
                logger.warning("Skipping unparsable session file: %s", file_path, exc_info=True)
                continue
