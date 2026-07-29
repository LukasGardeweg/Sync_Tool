from __future__ import annotations

import datetime as dt
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar, Protocol, runtime_checkable

from sync_tool.core.models import NormalizedSession
from sync_tool.providers.exceptions import NotSupportedByProvider
from sync_tool.storage.models import ProviderConnection


@dataclass(frozen=True)
class ProviderCapabilities:
    can_list: bool = False
    can_download: bool = False
    can_upload: bool = False
    can_import_files: bool = False
    requires_auth: bool = False


@dataclass(frozen=True)
class WorkoutRef:
    """A lightweight handle to a session, returned by list_sessions() before
    the (potentially expensive) full file payload is downloaded."""

    external_id: str
    provider_key: str
    start_time: dt.datetime
    sport_type: str | None = None
    duration_s: float | None = None
    distance_m: float | None = None


@runtime_checkable
class Provider(Protocol):
    key: ClassVar[str]
    capabilities: ClassVar[ProviderCapabilities]

    def authenticate(self, connection: ProviderConnection) -> None: ...

    def list_sessions(
        self, connection: ProviderConnection, date_from: dt.datetime, date_to: dt.datetime
    ) -> Iterable[WorkoutRef]: ...

    def download_session(self, connection: ProviderConnection, ref: WorkoutRef) -> NormalizedSession: ...

    def upload_session(self, connection: ProviderConnection, session: NormalizedSession) -> str | None: ...

    def import_from_path(self, connection: ProviderConnection, path: Path) -> Iterable[NormalizedSession]: ...


class BaseProvider:
    """Convenience base: methods raise NotSupportedByProvider by default so a
    provider only needs to override what its declared capabilities promise.
    The sync engine should still check capabilities before calling, so this
    is a defense-in-depth fail-fast, not the primary guard.
    """

    key: ClassVar[str] = "base"
    capabilities: ClassVar[ProviderCapabilities] = ProviderCapabilities()

    def authenticate(self, connection: ProviderConnection) -> None:
        if self.capabilities.requires_auth:
            raise NotImplementedError(f"{self.key}: authenticate() not implemented")

    def list_sessions(self, connection, date_from, date_to):
        raise NotSupportedByProvider(f"{self.key} does not support listing sessions")

    def download_session(self, connection, ref):
        raise NotSupportedByProvider(f"{self.key} does not support downloading sessions")

    def upload_session(self, connection, session):
        raise NotSupportedByProvider(f"{self.key} does not support uploading sessions")

    def import_from_path(self, connection, path: Path):
        raise NotSupportedByProvider(f"{self.key} does not support file import")

    def validate_config(self, config: dict) -> None:
        """Raise ValueError with a user-facing message if the config a
        connection is about to be created with is incomplete/invalid.
        Called before the connection is persisted, so a bad path/missing
        field is caught immediately in the UI instead of failing later,
        confusingly, at sync time. Default: no validation."""
