"""Normalizes each provider's sport-type vocabulary onto a small shared set.

Not every niche sport maps cleanly across platforms, so unmapped values fall
back to "other" while the original string is always preserved as
raw_sport_type on NormalizedSession — nothing is lost, display fidelity for
exotic sports just isn't guaranteed.
"""

from __future__ import annotations

OTHER = "other"

_CANONICAL = {
    "running",
    "cycling",
    "swimming",
    "walking",
    "hiking",
    "strength_training",
    "rowing",
    "skiing",
    "other",
}

# Maps "<provider_key>:<raw value, lowercased>" -> canonical sport type.
_PROVIDER_MAPS: dict[str, dict[str, str]] = {
    "polar": {
        "running": "running",
        "jogging": "running",
        "trail running": "running",
        "cycling": "cycling",
        "road biking": "cycling",
        "mountain biking": "cycling",
        "swimming": "swimming",
        "walking": "walking",
        "hiking": "hiking",
        "strength training": "strength_training",
        "rowing": "rowing",
        "cross-country skiing": "skiing",
        "downhill skiing": "skiing",
        # German session-name titles, as seen in the GDPR JSON export
        # (training-session_*.json) rather than the manual TCX/GPX export.
        "laufen": "running",
        "radfahren": "cycling",
        "rennrad": "cycling",
        "mountainbike": "cycling",
        "schwimmen": "swimming",
        "gehen": "walking",
        "wandern": "hiking",
        "krafttraining": "strength_training",
        "rudern": "rowing",
        "skilanglauf": "skiing",
        "ski alpin": "skiing",
        "abfahrtsski": "skiing",
    },
    "garmin": {
        "running": "running",
        "trail_running": "running",
        "treadmill_running": "running",
        "cycling": "cycling",
        "road_biking": "cycling",
        "mountain_biking": "cycling",
        "lap_swimming": "swimming",
        "open_water_swimming": "swimming",
        "walking": "walking",
        "hiking": "hiking",
        "strength_training": "strength_training",
        "rowing": "rowing",
        "resort_skiing": "skiing",
        "cross_country_skiing": "skiing",
    },
}


def normalize_sport_type(provider_key: str, raw_sport_type: str | None) -> str:
    if not raw_sport_type:
        return OTHER
    provider_map = _PROVIDER_MAPS.get(provider_key, {})
    return provider_map.get(raw_sport_type.strip().lower(), OTHER)
