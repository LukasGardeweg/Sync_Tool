"""Garmin Connect provider.

Garmin has no public developer program for individual/hobby devs to write
activities on a user's behalf, so this wraps the community `garminconnect`
library (built on the - now-deprecated-but-still-functional - `garth` auth
approach), the same building block used by most hobby sync tools. This is
explicitly against Garmin's ToS; the user has accepted that risk for
personal use.

Auth is a two-step flow because Garmin commonly requires an MFA code on
first login from a new client:
  1. authenticate() attempts a saved-session resume, then a credential
     login. If Garmin demands an MFA code, it raises MfaRequiredError and
     stashes the client_state needed to resume inside the connection's
     (encrypted) config under "pending_mfa_state".
  2. The caller (web UI wizard) prompts the user for the code and calls
     complete_mfa(connection, code), which resumes the login and persists
     the resulting session so future authenticate() calls don't need MFA
     again until Garmin invalidates the session.
"""

from __future__ import annotations

import datetime as dt
import logging
import tempfile
from collections.abc import Iterable
from pathlib import Path

from garminconnect import (
    Garmin,
    GarminConnectAuthenticationError,
    GarminConnectConnectionError,
    GarminConnectTooManyRequestsError,
)

from sync_tool.core.models import NormalizedSession
from sync_tool.core.sport_types import normalize_sport_type
from sync_tool.providers.base import BaseProvider, ProviderCapabilities, WorkoutRef
from sync_tool.providers.exceptions import AuthenticationError, AuthExpiredError, MfaRequiredError
from sync_tool.providers.registry import register_provider
from sync_tool.storage.crypto import decrypt_config, encrypt_config
from sync_tool.storage.models import ProviderConnection

logger = logging.getLogger(__name__)

_UPLOAD_EXTENSION = {"fit": "fit", "tcx": "tcx", "gpx": "gpx"}


def _load_config(connection: ProviderConnection) -> dict:
    if not connection.config_encrypted:
        return {}
    return decrypt_config(connection.config_encrypted)


def _save_config(connection: ProviderConnection, config: dict) -> None:
    connection.config_encrypted = encrypt_config(config)


@register_provider("garmin")
class GarminProvider(BaseProvider):
    key = "garmin"
    capabilities = ProviderCapabilities(
        can_list=True, can_download=True, can_upload=True, requires_auth=True
    )

    def _build_client(self, config: dict) -> Garmin:
        return Garmin(
            email=config.get("email"),
            password=config.get("password"),
            return_on_mfa=True,
        )

    def authenticate(self, connection: ProviderConnection) -> Garmin:
        config = _load_config(connection)
        client = self._build_client(config)
        session_dump = config.get("garth_session")

        try:
            if session_dump:
                mfa_status, _ = client.login(tokenstore=session_dump)
                if not mfa_status:
                    return client
                # A saved session shouldn't trigger MFA; if it does, treat it
                # like an expired session and fall through to a fresh login.
                logger.warning("Saved Garmin session unexpectedly requires MFA; re-authenticating")

            if not config.get("email") or not config.get("password"):
                raise AuthenticationError("Garmin connection has no stored email/password")

            mfa_status, client_state = client.login(tokenstore=None)
        except (GarminConnectTooManyRequestsError, GarminConnectConnectionError) as exc:
            raise AuthExpiredError(f"Garmin login failed: {exc}") from exc
        except GarminConnectAuthenticationError as exc:
            raise AuthenticationError(f"Garmin login failed: {exc}") from exc

        if mfa_status:
            config["pending_mfa_state"] = client_state
            _save_config(connection, config)
            raise MfaRequiredError("Garmin requires an MFA code to complete login")

        config.pop("pending_mfa_state", None)
        config["garth_session"] = client.client.dumps()
        _save_config(connection, config)
        return client

    def complete_mfa(self, connection: ProviderConnection, mfa_code: str) -> None:
        config = _load_config(connection)
        client_state = config.get("pending_mfa_state")
        if not client_state:
            raise AuthenticationError("No pending Garmin MFA login to complete")

        client = self._build_client(config)
        try:
            client.resume_login(client_state, mfa_code)
        except GarminConnectAuthenticationError as exc:
            raise AuthenticationError(f"Invalid Garmin MFA code: {exc}") from exc

        config.pop("pending_mfa_state", None)
        config["garth_session"] = client.client.dumps()
        _save_config(connection, config)

    def list_sessions(
        self, connection: ProviderConnection, date_from: dt.datetime, date_to: dt.datetime
    ) -> Iterable[WorkoutRef]:
        client = self.authenticate(connection)
        activities = client.get_activities_by_date(date_from.date().isoformat(), date_to.date().isoformat())
        for activity in activities:
            start_raw = activity.get("startTimeGMT")
            start_time = (
                dt.datetime.strptime(start_raw, "%Y-%m-%d %H:%M:%S").replace(tzinfo=dt.timezone.utc)
                if start_raw
                else None
            )
            if start_time is None:
                continue
            yield WorkoutRef(
                external_id=str(activity.get("activityId")),
                provider_key=self.key,
                start_time=start_time,
                sport_type=(activity.get("activityType") or {}).get("typeKey"),
                duration_s=activity.get("duration"),
                distance_m=activity.get("distance"),
            )

    def download_session(self, connection: ProviderConnection, ref: WorkoutRef) -> NormalizedSession:
        client = self.authenticate(connection)
        file_bytes = client.download_activity(ref.external_id, dl_fmt=Garmin.ActivityDownloadFormat.TCX)
        return NormalizedSession(
            sport_type=normalize_sport_type("garmin", ref.sport_type),
            raw_sport_type=ref.sport_type,
            start_time=ref.start_time,
            duration_s=float(ref.duration_s or 0.0),
            distance_m=ref.distance_m,
            file_format="tcx",
            file_bytes=file_bytes,
            source_provider_key=self.key,
            source_external_id=ref.external_id,
        )

    def upload_session(self, connection: ProviderConnection, session: NormalizedSession) -> str | None:
        client = self.authenticate(connection)
        suffix = _UPLOAD_EXTENSION[session.file_format]
        with tempfile.NamedTemporaryFile(suffix=f".{suffix}", delete=False) as tmp:
            tmp.write(session.file_bytes)
            tmp_path = Path(tmp.name)
        try:
            response = client.upload_activity(str(tmp_path))
        finally:
            tmp_path.unlink(missing_ok=True)

        return _extract_activity_id(response)


def _extract_activity_id(response) -> str | None:
    try:
        activities = response["detailedImportResult"]["activities"]
        return str(activities[0]["internalId"])
    except (KeyError, IndexError, TypeError):
        logger.debug("Could not extract Garmin activity id from upload response: %r", response)
        return None
