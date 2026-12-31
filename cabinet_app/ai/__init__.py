"""Optional AI layer for Cabinet. Feature flag defaults off; no real provider by default."""

from .advisor import build_summary
from .classifier import classify_with_ai
from .config import ai_enabled, ai_model, ai_provider
from .guardrails import audit, strip_identifiers

__all__ = [
    "ai_enabled",
    "ai_model",
    "ai_provider",
    "build_summary",
    "classify_with_ai",
    "strip_identifiers",
    "audit",
]
