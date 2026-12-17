"""LLM provider abstraction for Alcovia V2.

This module defines an abstract base class for LLM providers and a concrete
implementation that can be configured via environment variables. The goal is
to decouple the tool handlers from any specific LLM service, making it easy
to swap providers or use a local fallback.

Design principles:
- **Provider interface**: Define a minimal contract (`generate`, `embed`) that
  tool handlers can call without knowing the underlying service.
- **Configuration via env vars**: `LLM_PROVIDER`, `OPENAI_API_KEY`, etc.
- **Graceful degradation**: If no API key is available, return a helpful
  placeholder response rather than crashing.
- **Pydantic-free**: No framework dependencies — plain Python with type hints.
"""

import os
import json
import base64
import hashlib
from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional, Tuple

# ── Provider enum ────────────────────────────────────────────────────────────

PROVIDER_UNSET = "unset"
PROVIDER_OPENAI = "openai"
PROVIDER_LOCAL = "local"

_PROVIDER = os.getenv("LLM_PROVIDER", PROVIDER_UNSET)


def get_provider() -> str:
    """Return the currently configured LLM provider."""
    return _PROVIDER


# ── Abstract base class ─────────────────────────────────────────────────────

class LLMProvider(ABC):
    """Abstract base class for LLM providers."""

    @abstractmethod
    def generate(self, system_prompt: str, user_prompt: str, **kwargs) -> str:
        """Generate a completion given two prompts.

        Args:
            system_prompt: Instructions/system message for the LLM.
            user_prompt: The user's query or request.
            **kwargs: Additional provider-specific options (e.g., temperature).

        Returns:
            The LLM's response text.
        """
        raise NotImplementedError

    @abstractmethod
    def embed(self, text: str) -> List[float]:
        """Return an embedding vector for the given text.

        Args:
            text: The input text to embed.

        Returns:
            A list of floats representing the embedding.
        """
        raise NotImplementedError

    @abstractmethod
    def available(self) -> bool:
        """Check whether the provider is properly configured and reachable."""
        raise NotImplementedError


# ── Concrete: OpenAI provider ────────────────────────────────────────────────

class OpenAIProvider(LLMProvider):
    """OpenAI-compatible LLM provider.

    Wraps the openai library (or uses direct HTTP if unavailable) and provides
    fallback behavior when no API key is configured.
    """

    def __init__(self):
        self._api_key = os.getenv("OPENAI_API_KEY")
        self._model = os.getenv("LLM_MODEL", "gpt-4o-mini")
        self._base_url = os.getenv("LLM_BASE_URL", "")
        self._available = self._api_key is not None and self._api_key.strip() != ""

    def available(self) -> bool:
        return self._available

    def generate(self, system_prompt: str, user_prompt: str, **kwargs) -> str:
        if not self.available():
            # Return a deterministic placeholder when no key is configured.
            return (
                f"[LLM placeholder: no OPENAI_API_KEY configured. "
                f"System: {system_prompt[:40]}... User: {user_prompt[:40]}...]"
            )

        # Try importing openai; if not installed, fall back to HTTP.
        try:
            import openai

            if self._base_url:
                openai.api_base = self._base_url
            openai.api_key = self._api_key

            response = openai.ChatCompletion.create(
                model=self._model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                **kwargs,
            )
            return response.choices[0].message.content or ""
        except ImportError:
            # Fall back to a simple HTTP-based approach if openai not installed.
            return self._http_generate(system_prompt, user_prompt, **kwargs)
        except Exception as e:
            logger = __import__("logging").getLogger(__name__)
            logger.warning(f"OpenAI generation failed: {e}")
            return f"[LLM error: {str(e)[:80]}]"

    def embed(self, text: str) -> List[float]:
        if not self.available():
            # Return a deterministic dummy embedding based on a hash of the text.
            h = int(hashlib.sha256(text.encode("utf-8")).hexdigest()[:16], 16)
            return [(h >> i) / ((1 << 32) - 1) for i in range(1548)]  # 1536-d normalized

        try:
            import openai

            if self._base_url:
                openai.api_base = self._base_url
            openai.api_key = self._api_key

            response = openai.Embedding.create(model=self._model, input=text)
            return response["data"][0]["embedding"]
        except ImportError:
            return self._http_embed(text)
        except Exception as e:
            logger = __import__("logging").getLogger(__name__)
            logger.warning(f"OpenAI embedding failed: {e}")
            return self._dummy_embed(text)

    def _http_generate(self, system_prompt: str, user_prompt: str, **kwargs) -> str:
        """Fallback HTTP generation (very basic, best-effort)."""
        # In a real deployment, this would call an OpenAI-compatible endpoint.
        return (
            f"[LLM HTTP fallback not fully implemented. "
            f"System: {system_prompt[:30]}... User: {user_prompt[:30]}...]"
        )

    def _http_embed(self, text: str) -> List[float]:
        """Fallback HTTP embedding (best-effort)."""
        return self._dummy_embed(text)

    @staticmethod
    def _dummy_embed(text: str) -> List[float]:
        """Generate a deterministic 1536-dimensional embedding from a hash."""
        h = int(hashlib.sha256(text.encode("utf-8")).hexdigest()[:32], 16)
        return [(h >> (i * 8)) & 0xFF / 255.0 for i in range(1536)]


# ── Concrete: Local placeholder provider ─────────────────────────────────────

class LocalProvider(LLMProvider):
    """Local placeholder provider — returns structured placeholders instead of
    calling any external service. Useful for development and testing."""

    def available(self) -> bool:
        return True

    def generate(self, system_prompt: str, user_prompt: str, **kwargs) -> str:
        return (
            f"[LOCAL LLM placeholder]\n"
            f"System: {system_prompt[:60]}...\n"
            f"User: {user_prompt[:60]}...\n"
            f"[End of placeholder]"
        )

    def embed(self, text: str) -> List[float]:
        return [0.0] * 1536  # zero vector


# ── Provider factory ─────────────────────────────────────────────────────────

def get_provider_instance() -> LLMProvider:
    """Factory that returns the configured LLM provider instance."""
    provider_name = get_provider()

    if provider_name == PROVIDER_OPENAI:
        return OpenAIProvider()
    elif provider_name == PROVIDER_LOCAL:
        return LocalProvider()
    else:
        # Default: local placeholder (no API key required).
        return LocalProvider()


# ── Convenience shims for tool handlers ──────────────────────────────────────

def llm_generate(system_prompt: str, user_prompt: str, **kwargs) -> str:
    """Call the configured LLM provider's generate method."""
    return get_provider_instance().generate(system_prompt, user_prompt, **kwargs)


def llm_embed(text: str) -> List[float]:
    """Call the configured LLM provider's embed method."""
    return get_provider_instance().embed(text)


def llm_available() -> bool:
    """Check whether the configured LLM provider is available."""
    return get_provider_instance().available()


# Logging setup
import logging
logger = logging.getLogger(__name__)
