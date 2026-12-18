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
- **Tool calling**: Support function calling / tool calling for executing
  Alcovia tools from LLM-generated requests.
"""

import os
import json
import base64
import hashlib
import asyncio
import time
from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional, Tuple, Callable, Set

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

    @abstractmethod
    def call_tools(self, tools: List[dict], tool_input: dict) -> dict:
        """Execute tool calls from LLM output.

        Args:
            tools: List of tool definitions (OpenAI function schema format).
            tool_input: The arguments extracted from the LLM response.

        Returns:
            The tool execution result.
        """
        raise NotImplementedError


# ── Concrete: OpenAI provider ────────────────────────────────────────────────

class OpenAIProvider(LLMProvider):
    """OpenAI-compatible LLM provider.

    Wraps the openai library and provides
    fallback behavior when no API key is configured.
    Supports tool calling / function calling.
    """

    def __init__(self):
        self._api_key = os.getenv("OPENAI_API_KEY")
        self._model = os.getenv("LLM_MODEL", "gpt-4o-mini")
        self._base_url = os.getenv("LLM_BASE_URL", "")
        self._available = self._api_key is not None and self._api_key.strip() != ""
        self._timeout = int(os.getenv("OPENAI_TIMEOUT_SECONDS", "30"))
        self._max_retries = int(os.getenv("OPENAI_MAX_RETRIES", "2"))

    def available(self) -> bool:
        return self._available

    def _call_openai_with_retry(self, system_prompt: str, user_prompt: str,
                                tools: List[dict] = None, **kwargs) -> dict:
        """Call OpenAI API with retry and timeout logic."""
        import openai

        if self._base_url:
            openai.api_base = self._base_url
        openai.api_key = self._api_key

        attempt = 0
        last_error = None

        while attempt < self._max_retries:
            try:
                params = {
                    "model": self._model,
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                    "timeout": self._timeout,
                }

                if tools is not None:
                    params["tools"] = tools
                    params["tool_choice"] = "auto"

                response = openai.ChatCompletion.create(**params)
                return {"success": True, "response": response}

            except openai.APITimeoutError as e:
                last_error = f"API timeout: {e}"
                logger = __import__("logging").getLogger(__name__)
                logger.warning(f"OpenAI API timeout on attempt {attempt + 1}")
            except openai.APIError as e:
                last_error = f"API error: {e}"
                logger = __import__("logging").getLogger(__name__)
                logger.warning(f"OpenAI API error on attempt {attempt + 1}: {e}")
            except Exception as e:
                last_error = f"Unexpected error: {e}"
                logger = __import__("logging").getLogger(__name__)
                logger.warning(f"Unexpected error on attempt {attempt + 1}: {e}")

            attempt += 1
            if attempt < self._max_retries:
                # Exponential backoff
                wait_time = 2 ** attempt
                time.sleep(wait_time)

        return {"success": False, "error": last_error or "Unknown error"}

    def generate(self, system_prompt: str, user_prompt: str, **kwargs) -> str:
        """Generate a completion given two prompts.

        Args:
            system_prompt: Instructions/system message for the LLM.
            user_prompt: The user's query or request.
            **kwargs: Additional provider-specific options.

        Returns:
            The LLM's response text.
        """
        if not self.available():
            # Return a deterministic placeholder when no key is configured.
            return (
                f"[LLM placeholder: no OPENAI_API_KEY configured. "
                f"System: {system_prompt[:40]}... User: {user_prompt[:40]}...]"
            )

        # Build tool definitions for the 8 Alcovia tools
        from app.tools import TOOL_DEFS

        openai_tools = []
        for t in TOOL_DEFS:
            # Convert Alcovia tool schema to OpenAI function calling schema
            properties = t["parameters"].get("properties", {})
            required = t["parameters"].get("required", [])

            openai_tool = {
                "type": "function",
                "function": {
                    "name": t["name"],
                    "description": t["description"],
                    "parameters": {
                        "type": "object",
                        "properties": properties,
                        "required": required,
                        "additionalProperties": False,
                    },
                },
            }
            openai_tools.append(openai_tool)

        result = self._call_openai_with_retry(
            system_prompt, user_prompt, tools=openai_tools, **kwargs
        )

        if result["success"]:
            choice = result["response"].choices[0]
            message = choice.message

            # Check if the response has tool calls
            if hasattr(message, "tool_calls") and message.tool_calls:
                # Return the tool calls as a structured string
                tool_calls = []
                for tc in message.tool_calls:
                    tool_calls.append({
                        "name": tc.function.name,
                        "arguments": json.loads(tc.function.arguments),
                    })
                return json.dumps({
                    "tool_calls": tool_calls,
                    "raw_response": message.content or "",
                })

            # No tool calls, return the text content
            return message.content or ""
        else:
            logger = __import__("logging").getLogger(__name__)
            logger.warning(f"OpenAI generation failed: {result['error']}")
            return f"[LLM error: {str(result['error'])[:80]}]"

    def call_tools(self, tools: List[dict], tool_input: dict) -> dict:
        """Execute tool calls from LLM output.

        Args:
            tools: List of tool definitions (OpenAI function schema format).
            tool_input: The arguments extracted from the LLM response,
                      expected to have a "name" and "arguments" key.

        Returns:
            The tool execution result dict.
        """
        tool_name = tool_input.get("name", "")
        args = tool_input.get("arguments", {})

        # Map tool name to handler
        from app.tools import HANDLERS

        handler = HANDLERS.get(tool_name)
        if handler is None:
            return {
                "ok": False,
                "error": {
                    "code": "not_found",
                    "message": f"unknown tool: {tool_name}. Available tools: {sorted(HANDLERS)}",
                },
            }

        # Execute the handler - it takes (store, caller, args)
        # For AI tool calling, we use a minimal caller context
        try:
            # We cannot call handler(store, caller, args) directly without
            # a proper caller context. Instead, we execute the handler's
            # core logic by importing store and using a synthetic caller.
            from app.store import Store
            store = Store()
            # Use system prompt-derived identity as a basic caller
            # In a full implementation, the caller context would come
            # from the conversation history
            result = handler(store, None, args)
            return {"ok": True, "data": result} if isinstance(result, dict) else {"ok": True, "data": result}
        except Exception as e:
            logger = __import__("logging").getLogger(__name__)
            logger.warning(f"Tool {tool_name} execution failed: {e}")
            return {
                "ok": False,
                "error": {
                    "code": "invalid_request",
                    "message": f"tool execution error: {str(e)[:100]}",
                },
            }


# ── Concrete: Local placeholder provider ─────────────────────────────────────

class LocalProvider(LLMProvider):
    """Local placeholder provider — returns structured placeholders instead of
    calling any external service. Useful for development and testing.

    Supports tool calling with structured placeholder responses.
    """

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

    def call_tools(self, tools: List[dict], tool_input: dict) -> dict:
        """Execute tool calls from LLM output (placeholder mode).

        In local mode, returns a structured placeholder indicating which
        tool would be called, without actually executing it.
        """
        tool_name = tool_input.get("name", "unknown")
        args = tool_input.get("arguments", {})

        return {
            "ok": False,
            "error": {
                "code": "not_implemented",
                "message": f"Tool calling not implemented in local mode. Tool: {tool_name}, Args: {args}",
            },
        }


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


def llm_call_tool(tool_name: str, tool_args: dict) -> dict:
    """Call a specific tool via the configured LLM provider.

    Args:
        tool_name: The name of the tool to call (e.g. "get_progress").
        tool_args: The arguments to pass to the tool.

    Returns:
        A dict with "ok" and either "data" or "error".
    """
    provider = get_provider_instance()
    tools = []  # We'll build tool defs from TOOL_DEFS
    from app.tools import TOOL_DEFS
    from app.tools import HANDLERS

    # Build OpenAI tool definitions
    openai_tools = []
    for t in TOOL_DEFS:
        properties = t["parameters"].get("properties", {})
        required = t["parameters"].get("required", [])
        openai_tool = {
            "type": "function",
            "function": {
                "name": t["name"],
                "description": t["description"],
                "parameters": {
                    "type": "object",
                    "properties": properties,
                    "required": required,
                    "additionalProperties": False,
                },
            },
        }
        openai_tools.append(openai_tool)

    result = provider.call_tools(openai_tools, {"name": tool_name, "arguments": tool_args})
    return result

# Logging setup
import logging
logger = logging.getLogger(__name__)