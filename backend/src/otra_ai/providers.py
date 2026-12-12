"""OpenAI-compatible provider adapters.

NVIDIA NIM and OpenRouter both expose ``POST /chat/completions`` with the same
envelope, so one adapter covers them. Model-specific parameters are opt-in per
:class:`ProviderSpec`; we never spray ``reasoning_effort`` or
``chat_template_kwargs`` at models that may reject them.

Everything here is async. The same ``httpx.AsyncClient`` (and therefore the same
connection pool) is reused for every request.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Iterable, Literal

import httpx

from .errors import ProviderError
from .settings import AISettings

ProviderKind = Literal["nvidia", "openrouter"]

_TIMEOUT = httpx.Timeout(25.0, connect=8.0)


@dataclass(frozen=True)
class ProviderSpec:
    key: str
    label: str
    kind: ProviderKind
    base_url: str
    model: str
    api_key: str = field(repr=False)
    timeout_seconds: float = 25.0
    supports_reasoning: bool = False
    supports_seed: bool = False
    notes: str = ""

    @property
    def configured(self) -> bool:
        return bool(self.api_key and self.model and self.base_url)

    @property
    def url(self) -> str:
        return self.base_url.rstrip("/") + "/chat/completions"


@dataclass
class Completion:
    text: str
    model: str
    usage: dict[str, int] = field(default_factory=dict)


def _retry_after(response: httpx.Response) -> float | None:
    raw = response.headers.get("retry-after")
    if not raw:
        return None
    try:
        value = float(raw)
    except ValueError:
        return None
    return max(0.0, min(value, 120.0))


def _classify(status: int) -> str:
    if status in (401, 403):
        return "auth"
    if status == 429:
        return "rate_limit"
    if status == 404:
        return "unsupported"
    if status in (400, 405, 409, 415, 422):
        return "bad_request"
    if status >= 500:
        return "server"
    return "server"


class ChatProvider:
    """One provider/model pair behind the common completion interface."""

    def __init__(self, spec: ProviderSpec, client: httpx.AsyncClient) -> None:
        self.spec = spec
        self._client = client

    # --- request construction -----------------------------------------
    def _headers(self) -> dict[str, str]:
        headers = {
            "Authorization": f"Bearer {self.spec.api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        if self.spec.kind == "openrouter":
            headers["X-Title"] = "OTRA"
        return headers

    def _payload(
        self,
        messages: list[dict[str, str]],
        *,
        max_tokens: int,
        temperature: float,
        stream: bool,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": self.spec.model,
            "messages": messages,
            "max_tokens": max(1, min(max_tokens, 4096)),
            "temperature": max(0.0, min(temperature, 1.0)),
            "top_p": 0.95,
            "stream": stream,
        }
        if self.spec.supports_seed:
            payload["seed"] = 42
        return payload

    # --- non-streaming -------------------------------------------------
    async def complete(
        self,
        messages: list[dict[str, str]],
        *,
        max_tokens: int,
        temperature: float = 0.4,
    ) -> Completion:
        payload = self._payload(
            messages, max_tokens=max_tokens, temperature=temperature, stream=False
        )
        try:
            response = await self._client.post(
                self.spec.url,
                json=payload,
                headers=self._headers(),
                timeout=self.spec.timeout_seconds,
            )
        except httpx.TimeoutException as exc:
            raise ProviderError("Provider timed out", kind="timeout") from exc
        except httpx.HTTPError as exc:
            raise ProviderError("Provider connection failed", kind="network") from exc

        self._check_status(response)

        try:
            body = response.json()
        except ValueError as exc:
            raise ProviderError("Malformed provider response", kind="malformed") from exc

        return self._parse_completion(body)

    def _parse_completion(self, body: Any) -> Completion:
        if not isinstance(body, dict):
            raise ProviderError("Malformed provider response", kind="malformed")
        choices = body.get("choices")
        if not isinstance(choices, list) or not choices:
            raise ProviderError("Empty provider response", kind="malformed")
        message = choices[0].get("message") if isinstance(choices[0], dict) else None
        content = message.get("content") if isinstance(message, dict) else None
        if isinstance(content, list):
            # Some compatible gateways return content parts.
            content = "".join(
                part.get("text", "")
                for part in content
                if isinstance(part, dict) and part.get("type") in (None, "text")
            )
        if not isinstance(content, str) or not content.strip():
            raise ProviderError("Empty provider response", kind="malformed")

        usage_raw = body.get("usage") or {}
        usage = {
            key: int(value)
            for key, value in usage_raw.items()
            if isinstance(value, (int, float)) and key.endswith("tokens")
        }
        model = body.get("model") or self.spec.model
        return Completion(text=content.strip(), model=str(model), usage=usage)

    # --- health ---------------------------------------------------------
    async def check(self, *, max_tokens: int = 16) -> None:
        """One minimal completion used as a health probe.

        Success means the endpoint accepted the credential and answered with a
        valid HTTP response. Response *content* is deliberately not parsed: a
        reasoning model can spend a short token budget before emitting any text,
        and that is not a broken provider.
        """
        payload = self._payload(
            [{"role": "user", "content": "Reply with OK."}],
            max_tokens=max_tokens,
            temperature=0.0,
            stream=False,
        )
        try:
            response = await self._client.post(
                self.spec.url,
                json=payload,
                headers=self._headers(),
                timeout=self.spec.timeout_seconds,
            )
        except httpx.TimeoutException as exc:
            raise ProviderError("Provider timed out", kind="timeout") from exc
        except httpx.HTTPError as exc:
            raise ProviderError("Provider connection failed", kind="network") from exc
        self._check_status(response)

    # --- streaming ------------------------------------------------------
    async def stream(
        self,
        messages: list[dict[str, str]],
        *,
        max_tokens: int,
        temperature: float = 0.4,
    ) -> AsyncIterator[str]:
        payload = self._payload(
            messages, max_tokens=max_tokens, temperature=temperature, stream=True
        )
        produced = False
        try:
            async with self._client.stream(
                "POST",
                self.spec.url,
                json=payload,
                headers={**self._headers(), "Accept": "text/event-stream"},
                timeout=self.spec.timeout_seconds,
            ) as response:
                if response.status_code >= 400:
                    await response.aread()
                    self._check_status(response)

                async for line in response.aiter_lines():
                    if not line or line.startswith(":"):
                        continue
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    try:
                        event = json.loads(data)
                    except ValueError as exc:
                        raise ProviderError(
                            "Malformed provider stream", kind="malformed"
                        ) from exc
                    if isinstance(event, dict) and event.get("error"):
                        raise ProviderError("Provider stream error", kind="server")
                    choices = event.get("choices") if isinstance(event, dict) else None
                    if not isinstance(choices, list) or not choices:
                        continue
                    delta = choices[0].get("delta") or {}
                    chunk = delta.get("content") if isinstance(delta, dict) else None
                    if isinstance(chunk, str) and chunk:
                        produced = True
                        yield chunk
        except httpx.TimeoutException as exc:
            raise ProviderError("Provider stream timed out", kind="timeout") from exc
        except httpx.HTTPError as exc:
            raise ProviderError("Provider stream failed", kind="network") from exc

        if not produced:
            raise ProviderError("Empty provider stream", kind="malformed")

    # --- shared ---------------------------------------------------------
    def _check_status(self, response: httpx.Response) -> None:
        if response.status_code < 400:
            return
        kind = _classify(response.status_code)
        raise ProviderError(
            f"Provider returned HTTP {response.status_code}",
            kind=kind,
            retry_after=_retry_after(response),
            upstream_status=response.status_code,
        )


def build_providers(settings: AISettings) -> dict[str, ProviderSpec]:
    """Build the configured provider registry.

    A slot without a key or model is simply absent: the router skips it rather
    than pretending it is available. OpenRouter is only present when both its
    key and model identifier are configured explicitly.
    """
    keys = settings.provider_keys()
    timeout = settings.ai_request_timeout_seconds
    slots: Iterable[tuple[str, str, str, bool]] = (
        ("nemotron_bolt", "Nemotron 3.5 Bolt", settings.nvidia_model_nemotron_bolt, True),
        ("gpt_oss", "GPT-OSS 20B", settings.nvidia_model_gpt_oss, False),
        ("mistral_large", "Mistral Large", settings.nvidia_model_mistral_large, False),
        ("step_preview", "Step 5 Preview", settings.nvidia_model_step_preview, False),
        ("muse_glimmer", "Muse Glimmer 30B", settings.nvidia_model_muse_glimmer, False),
    )
    providers: dict[str, ProviderSpec] = {}
    for key, label, model, reasoning in slots:
        api_key = keys.get(key, "")
        if not api_key or not model:
            continue
        providers[key] = ProviderSpec(
            key=key,
            label=label,
            kind="nvidia",
            base_url=settings.nvidia_base_url,
            model=model,
            api_key=api_key,
            timeout_seconds=timeout,
            supports_reasoning=reasoning,
        )

    openrouter_key = settings.openrouter_api_key.get_secret_value()
    if openrouter_key and settings.openrouter_model:
        providers["openrouter"] = ProviderSpec(
            key="openrouter",
            label=f"OpenRouter ({settings.openrouter_model})",
            kind="openrouter",
            base_url=settings.openrouter_base_url,
            model=settings.openrouter_model,
            api_key=openrouter_key,
            timeout_seconds=timeout,
        )
    return providers
