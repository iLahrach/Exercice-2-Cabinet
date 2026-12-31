"""Optional AI document classification that augments medical.receive() regex logic.

The AI suggestion is advisory only: the existing regex result remains the
default for transmission decisions, and the doctor always has the final say.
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
    """Instantiate the configured AI provider.

    Returns None when AI is disabled, the provider is unknown, or instantiation
    fails (e.g. missing API key). Callers must handle None -- the system falls
    back to regex classification and manual review.
    """
    if not ai_enabled():
        return None
    cls = _PROVIDERS.get(ai_provider())
    if cls is None:
        return None
    try:
        return cls()
    except Exception:
        return None


def classify_with_ai(text: str) -> str | None:
    """Return an AI-suggested document type, or None if AI is unavailable.

    Patient identifiers are stripped before the text reaches the provider.
    """
    provider = get_provider()
    if provider is None:
        return None
    safe = strip_identifiers(text or "")
    try:
        return provider.classify(safe)
    except Exception:
        return None
