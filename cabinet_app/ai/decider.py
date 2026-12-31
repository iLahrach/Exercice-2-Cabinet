"""Autonomous AI decision engine for Cabinet medical document processing.

The decider lets an AI provider make approve/reject/hold decisions on pending
inbox reports, but only when the decision satisfies the doctor's prerequisites
(everything checked by medical.receive()). If the AI decision would violate a
prerequisite, the deterministic regex logic is used instead and the override
is logged.

All AI interaction is opt-in (AI_AUTONOMOUS=1) and patient identifiers are
stripped before any context reaches the provider.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from .config import ai_autonomous, ai_model, ai_provider
from .guardrails import audit, strip_identifiers

# Decision labels returned by providers
APPROVE = "approve"
REJECT = "reject"
HOLD = "hold"
NONE = "none"


@dataclass
class AIDecision:
    """Result of an autonomous AI decision attempt."""

    decision: str  # one of APPROVE, REJECT, HOLD, NONE
    provider: str
    model: str
    payload_chars: int
    reason: str = ""  # human-readable explanation
    safe: bool = True  # whether the AI decision passed prerequisite validation


def _provider_decide(provider, context: str) -> str:
    """Call provider.decide(context), returning 'none' if unsupported or failing."""
    decide = getattr(provider, "decide", None)
    if decide is None:
        return NONE
    try:
        result = decide(context)
        if result in (APPROVE, REJECT, HOLD):
            return result
    except Exception:
        pass
    return NONE


def decide_for_report(
    context: str,
    *,
    validate: Callable[[str, str], bool] | None = None,
) -> AIDecision:
    """Ask the configured AI provider for an autonomous decision.

    *context* is the sanitized (identifier-stripped) text sent to the provider.
    *validate* is an optional callable(decision, context) -> bool that returns
    True when the AI decision satisfies the doctor's prerequisites. When omitted,
    every AI decision is considered safe.

    Returns an AIDecision. If AI is disabled or unavailable, decision is NONE
    and safe is True (no override needed).
    """
    if not ai_autonomous():
        return AIDecision(
            NONE, "disabled", ai_model(), 0, "AI autonome désactivé", safe=True
        )

    provider_name = ai_provider()
    # Import lazily to avoid hard dependency on NVIDIA NIM when unused
    ProviderCls: type[Any]
    if provider_name == "mock":
        from .mock import MockProvider as ProviderCls
    elif provider_name == "nvidia-nim":
        from .nim import NVIDIANIMProvider as ProviderCls
    else:
        return AIDecision(
            NONE, provider_name, ai_model(), 0, "Provider inconnu", safe=True
        )

    try:
        provider = ProviderCls()
    except Exception:
        return AIDecision(
            NONE, provider_name, ai_model(), 0, "Provider indisponible", safe=True
        )

    safe = strip_identifiers(context or "")
    decision = _provider_decide(provider, safe)
    record = audit(provider_name, ai_model(), safe)

    if decision == NONE:
        return AIDecision(
            NONE,
            provider_name,
            ai_model(),
            record["payload_chars"],
            "Aucune décision de l'IA",
            safe=True,
        )

    if validate is not None and not validate(decision, safe):
        return AIDecision(
            decision,
            provider_name,
            ai_model(),
            record["payload_chars"],
            f"Décision IA rejetée ({decision}): violerait les prérequis du médecin",
            safe=False,
        )

    reason = {
        APPROVE: "Bilan approuvé par l'IA et transmis automatiquement.",
        REJECT: "Bilan rejeté par l'IA: aucune autorisation active ou document non conforme.",
        HOLD: "Bilan retenu par l'IA: relecture médicale requise avant envoi.",
    }[decision]
    return AIDecision(
        decision,
        provider_name,
        ai_model(),
        record["payload_chars"],
        reason,
        safe=True,
    )
