"""Optional natural-language query interface over clinic data (read-only).

The chat module answers questions about clinic data using an AI provider, but
never transmits, allows, or revokes anything. Patient identifiers are stripped
from both the question and the context before they reach the provider.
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


def answer(question: str, context: str) -> str | None:
    """Return a read-only answer, or None if AI is unavailable.

    Never contains a transmit, allow, or revoke directive.
    """
    provider = get_provider()
    if provider is None:
        return None
    safe_q = strip_identifiers(question or "")
    safe_c = strip_identifiers(context or "")
    try:
        return provider.summarize(f"Question: {safe_q}\nContexte: {safe_c}")
    except Exception:
        return None
