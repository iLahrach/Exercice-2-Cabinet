"""NVIDIA NIM provider -- OpenAI-compatible API.

Requires ``AI_PROVIDER=nvidia-nim`` and ``NVIDIA_API_KEY`` (free tier via the
NVIDIA Developer Program, no credit card). Falls back gracefully when the key
is missing or the provider is unreachable.
"""

import httpx

from .config import ai_api_key, ai_base_url, ai_model


class NVIDIANIMProvider:
    """Client for NVIDIA NIM's OpenAI-compatible chat completions endpoint."""

    def __init__(self) -> None:
        if not ai_api_key():
            raise ValueError("NVIDIA_API_KEY must be set for the nvidia-nim provider")

    def _headers(self) -> dict:
        return {
            "Authorization": f"Bearer {ai_api_key()}",
            "Content-Type": "application/json",
        }

    def _post(self, messages: list, max_tokens: int, temperature: float) -> str:
        payload = {
            "model": ai_model(),
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        with httpx.Client(timeout=15.0) as client:
            resp = client.post(
                f"{ai_base_url()}/chat/completions",
                headers=self._headers(),
                json=payload,
            )
            resp.raise_for_status()
            data = resp.json()
        return data["choices"][0]["message"]["content"].strip()

    def classify(self, text: str) -> str:
        return self._post(
            [
                {
                    "role": "system",
                    "content": (
                        "Classify this medical document as 'ordonnance' or 'bilan'. "
                        "Reply with only the label, in lowercase."
                    ),
                },
                {"role": "user", "content": text[:2000]},
            ],
            max_tokens=10,
            temperature=0.0,
        ).lower()

    def summarize(self, context: str) -> str:
        return self._post(
            [
                {
                    "role": "system",
                    "content": (
                        "Explain the supplied workflow reason in French and suggest "
                        "one administrative check for the doctor. Use only the "
                        "supplied facts. Do not infer medical findings or recommend "
                        "authorization, rejection, or transmission."
                    ),
                },
                {"role": "user", "content": context[:3000]},
            ],
            max_tokens=200,
            temperature=0.3,
        )

    def decide(self, context: str) -> str:
        """Ask NVIDIA NIM for an autonomous decision: 'approve', 'reject', 'hold', or 'none'.

        The model is instructed to only approve when all prerequisites are met
        (patient identified, active permit, valid bilan, no duplicate). Any
        ambiguity results in 'hold'. Returns 'none' if the response is
        unparsable.
        """
        try:
            raw = (
                self._post(
                    [
                        {
                            "role": "system",
                            "content": (
                                "You are an autonomous clinical decision assistant for a "
                                "medical prescription transmission system. Decide whether "
                                "to approve, reject, or hold a document. Reply with ONLY "
                                "one word: 'approve' if the patient is identified, has an "
                                "active permit, the document is a valid bilan, and there is "
                                "no duplicate; 'reject' if the sender is unknown, the "
                                "document is invalid, or there is no active permit; "
                                "'hold' if anything is ambiguous or missing. No other "
                                "text."
                            ),
                        },
                        {"role": "user", "content": context[:3000]},
                    ],
                    max_tokens=10,
                    temperature=0.0,
                )
                .lower()
                .strip()
            )
            if raw in ("approve", "reject", "hold"):
                return raw
        except Exception:
            pass
        return "none"
