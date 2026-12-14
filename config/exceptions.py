class ProviderConfigurationError(RuntimeError):
    """An external provider cannot be called because server config is missing."""


class ExternalProviderError(RuntimeError):
    """An external mapping or routing provider failed or returned bad data."""
