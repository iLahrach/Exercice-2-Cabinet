"""Read-only clinical decision support: summaries and risk flags for doctor review.

The advisor never makes transmission, allow, or revoke decisions. It produces
plain-language summaries and risk flags that the doctor reads before deciding.
"""

from .config import ai_enabled, ai_provider
from .guardrails import strip_identifiers
from .mock import MockProvider
from .nim import NVIDIANIMProvider

_PROVIDERS = {
    "mock": MockProvider,
    "nvidia-nim": NVIDIANIMProvider,
}


def get_provider():
    """Instantiate the configured AI provider, or None when unavailable."""
    if not ai_enabled():
        return None
    cls = _PROVIDERS.get(ai_provider())
    if cls is None:
        return None
    try:
        return cls()
    except Exception:
        return None


def build_summary(context: str) -> str | None:
    """Return a plain-language advisory summary, or None if AI is unavailable.

    The summary is read-only: it never contains a transmit, allow, or revoke
    directive. Patient identifiers are stripped before the context reaches the
    provider.
    """
    provider = get_provider()
    if provider is None:
        return None
    safe = strip_identifiers(context or "")
    try:
        return provider.summarize(safe)
    except Exception:
        return None
