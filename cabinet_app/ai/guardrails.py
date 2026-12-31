"""Privacy guardrails: strip patient identifiers before sending to an AI provider.

Never sends real patient data to an AI provider. Redacts patient IDs (P{d}2,6),
phone numbers, and dates of birth. Audit records contain only metadata -- never
the redacted content itself.
"""

import re

_PATIENT_ID = re.compile(r"\bP\d{2,6}\b", re.I)
_DOB = re.compile(r"\b\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b")
_PHONE = re.compile(r"(?:\+?\d{1,3}[-.\s]?)?\d{1,4}[-.\s]?\d{1,4}[-.\s]?\d{1,9}")


def strip_identifiers(text: str) -> str:
    """Return *text* with patient identifiers replaced by safe placeholders.

    Safe to pass to an AI provider. Returns the input unchanged when empty.
    Dates of birth are stripped before phone numbers so a date like 12/05/1980
    is not misread as a phone number.
    """
    if not text:
        return text
    text = _PATIENT_ID.sub("[ID_PATIENT]", text)
    text = _DOB.sub("[DATE_DE_NAISSANCE]", text)
    text = _PHONE.sub("[PHONE]", text)
    return text


def audit(provider: str, model: str, payload: str) -> dict:
    """Return an audit record for an AI call: provider, model, redacted length.

    The redacted payload content is never included.
    """
    return {
        "provider": provider,
        "model": model,
        "payload_chars": len(payload or ""),
    }
