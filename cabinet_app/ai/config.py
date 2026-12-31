"""AI provider configuration from environment variables only. No secrets in code.

Values are read lazily at call time so that ``python-dotenv`` can load the
``.env`` file (in the app's startup lifespan) before they are evaluated.
"""

import os


def ai_enabled() -> bool:
    return os.getenv("AI_ENABLED", "0").lower() in ("1", "true", "yes", "on")


def ai_provider() -> str:
    return os.getenv("AI_PROVIDER", "mock")


def ai_model() -> str:
    return os.getenv("AI_MODEL", "stub-v1")


def ai_api_key() -> str:
    return os.getenv("NVIDIA_API_KEY", "")


def ai_base_url() -> str:
    return os.getenv("AI_BASE_URL", "https://integrate.api.nvidia.com/v1")


def ai_autonomous() -> bool:
    return os.getenv("AI_AUTONOMOUS", "0").lower() in ("1", "true", "yes", "on")


__all__ = [
    "ai_enabled",
    "ai_provider",
    "ai_model",
    "ai_api_key",
    "ai_base_url",
    "ai_autonomous",
]
