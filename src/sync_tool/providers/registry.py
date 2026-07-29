from __future__ import annotations

from typing import Callable, TypeVar

from sync_tool.providers.base import BaseProvider

PROVIDERS: dict[str, type[BaseProvider]] = {}

T = TypeVar("T", bound=type[BaseProvider])


def register_provider(key: str) -> Callable[[T], T]:
    def decorator(cls: T) -> T:
        PROVIDERS[key] = cls
        return cls

    return decorator


def get_provider(key: str) -> BaseProvider:
    try:
        provider_cls = PROVIDERS[key]
    except KeyError:
        raise KeyError(f"Unknown provider key: {key!r}. Registered: {sorted(PROVIDERS)}") from None
    return provider_cls()
