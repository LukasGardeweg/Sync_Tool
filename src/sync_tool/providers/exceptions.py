class ProviderError(Exception):
    """Base class for all provider-raised errors."""


class NotSupportedByProvider(ProviderError):
    """Raised when the sync engine calls a capability a provider doesn't declare."""


class AuthenticationError(ProviderError):
    """Login/token exchange failed outright."""


class AuthExpiredError(ProviderError):
    """A previously-valid session/token has expired or been revoked mid-use.

    Distinguished from AuthenticationError so the engine/UI can react
    differently (e.g. mark a connection "needs reconnect" instead of just
    failing the current call).
    """


class MfaRequiredError(ProviderError):
    """Login paused pending an out-of-band MFA code.

    The provider has stashed whatever state it needs to resume in the
    connection's config (encrypted, same as everything else) - the caller
    should prompt the user for a code and call the provider's
    provider-specific "complete_mfa" method, not retry authenticate() as-is.
    """
