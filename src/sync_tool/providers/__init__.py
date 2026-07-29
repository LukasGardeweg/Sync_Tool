"""Importing this package registers all built-in providers (via their
@register_provider decorators) into providers.registry.PROVIDERS."""

from sync_tool.providers import garmin as _garmin  # noqa: F401
from sync_tool.providers import polar_file_import as _polar_file_import  # noqa: F401
