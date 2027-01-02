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

REVIEW_REASONS = {
    "Non autorisé": "Aucune autorisation active.",
    "À vérifier": "Le document nécessite une vérification manuelle.",
    "Nouvelle autorisation requise": "Cette version a déjà fait l’objet d’une transmission.",
    "Expéditeur inconnu": "L’expéditeur n’a pas été rapproché du registre.",
    "Bilan non conforme": "Le document ne correspond pas aux critères de réception.",
    "hold": "Un ancien résultat automatique a placé ce document en attente.",
}


def advise_review(decision: str) -> str | None:
    """Send a fixed workflow reason without report text or identifiers."""
    reason = REVIEW_REASONS.get(decision)
    if reason is None:
        return None
    return build_summary(
        f"Motif de revue administrative : {reason} "
        "Proposez un contrôle humain, sans avis médical ni consigne de transmission."
    )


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
