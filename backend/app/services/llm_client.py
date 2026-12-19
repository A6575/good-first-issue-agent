"""Shared LLM interface: Gemini (primary) and OpenRouter (`:free`, fallback).

No Groq. No module outside this file talks to a concrete provider.
"""

from __future__ import annotations

from typing import Protocol

import httpx

from app.core.config import Settings, get_settings

GEMINI_MODEL = "gemini-flash-lite-latest"
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
OPENROUTER_MODEL = "google/gemini-2.0-flash-exp:free"
MAX_OUTPUT_TOKENS = 512


class LLMError(Exception):
    """Generic provider failure."""


class LLMRateLimited(LLMError):
    """429 or exhausted quota: degrade to rules."""


class LLMUnavailable(LLMError):
    """No key, no network or a non-recoverable error."""


class LLMClient(Protocol):
    name: str

    async def complete(self, prompt: str, *, system: str | None = None) -> str: ...


class NullClient:
    """Null client: it always degrades to rules. Use it in tests and without a key."""

    name = "null"

    async def complete(self, prompt: str, *, system: str | None = None) -> str:
        raise LLMUnavailable("no hay cliente LLM configurado")


def is_rate_limit(message: str) -> bool:
    lowered = message.lower()
    return "429" in lowered or "resource_exhausted" in lowered or "rate limit" in lowered


class GeminiClient:
    name = "gemini"

    def __init__(self, api_key: str, *, model: str = GEMINI_MODEL) -> None:
        if not api_key:
            raise LLMUnavailable("GEMINI_API_KEY vacío")
        self._api_key = api_key
        self._model = model
        self._client = None

    def _genai(self):
        if self._client is None:
            from google import genai

            self._client = genai.Client(api_key=self._api_key)
        return self._client

    async def complete(self, prompt: str, *, system: str | None = None) -> str:
        from google.genai import types

        config = types.GenerateContentConfig(
            temperature=0.0,
            max_output_tokens=MAX_OUTPUT_TOKENS,
            system_instruction=system,
        )
        try:
            response = await self._genai().aio.models.generate_content(
                model=self._model, contents=prompt, config=config
            )
        except Exception as exc:  # the SDK changes exceptions between versions
            message = str(exc)
            if is_rate_limit(message):
                raise LLMRateLimited(message) from exc
            raise LLMUnavailable(message) from exc
        return (response.text or "").strip()


class OpenRouterClient:
    name = "openrouter"

    def __init__(
        self,
        api_key: str,
        *,
        model: str = OPENROUTER_MODEL,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout: float = 30.0,
    ) -> None:
        if not api_key:
            raise LLMUnavailable("OPENROUTER_API_KEY vacío")
        self._api_key = api_key
        self._model = model
        self._transport = transport
        self._timeout = timeout

    async def complete(self, prompt: str, *, system: str | None = None) -> str:
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})
        try:
            async with httpx.AsyncClient(
                timeout=self._timeout, transport=self._transport
            ) as client:
                response = await client.post(
                    OPENROUTER_URL,
                    headers={
                        "Authorization": f"Bearer {self._api_key}",
                        "Content-Type": "application/json",
                    },
                    json={
                        "model": self._model,
                        "messages": messages,
                        "temperature": 0.0,
                        "max_tokens": MAX_OUTPUT_TOKENS,
                    },
                )
        except httpx.HTTPError as exc:
            raise LLMUnavailable(str(exc)) from exc

        if response.status_code == 429:
            raise LLMRateLimited(response.text)
        if response.status_code >= 400:
            raise LLMUnavailable(f"HTTP {response.status_code}: {response.text[:200]}")
        try:
            return (response.json()["choices"][0]["message"]["content"] or "").strip()
        except (KeyError, IndexError, ValueError) as exc:
            raise LLMUnavailable("respuesta de OpenRouter sin contenido") from exc


class FallbackClient:
    """Try the primary and, if it fails, the fallback."""

    def __init__(self, primary: LLMClient, secondary: LLMClient) -> None:
        self._primary = primary
        self._secondary = secondary
        self.name = primary.name

    @property
    def secondary(self) -> LLMClient:
        return self._secondary

    async def complete(self, prompt: str, *, system: str | None = None) -> str:
        try:
            return await self._primary.complete(prompt, system=system)
        except LLMError:
            return await self._secondary.complete(prompt, system=system)


def make_llm_client(settings: Settings | None = None) -> LLMClient:
    cfg = settings or get_settings()
    primary: LLMClient | None = None
    if cfg.gemini_api_key:
        primary = GeminiClient(cfg.gemini_api_key)
    if cfg.openrouter_api_key:
        secondary: LLMClient = OpenRouterClient(cfg.openrouter_api_key)
        return FallbackClient(primary, secondary) if primary else secondary
    return primary or NullClient()
