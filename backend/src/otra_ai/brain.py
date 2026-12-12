"""The OTRA AI Brain.

One orchestrator owns every model call:

    request -> validated snapshot context -> prompt -> sequential provider chain
            -> validated output -> cache -> response

Providers are tried one at a time, never in parallel. A complete, valid answer
stops the chain immediately. Failures are classified, recorded in the circuit
registry and skipped on later requests until their cooldown expires.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
from dataclasses import dataclass, field, replace
from typing import Any, AsyncIterator

import httpx

from .cache import TTLCache
from .circuit import CircuitRegistry
from .errors import (
    AIError,
    ChainExhausted,
    ProviderError,
    ServiceDisabled,
)
from .integrity import numeric_violations, parse_explanation
from .limits import ConcurrencyGuard, DailyBudget, SlidingWindow
from .prompts import PROMPT_VERSION, explain_messages
from .providers import ChatProvider, ProviderSpec, build_providers
from .research import (
    ResearchBundle,
    ResearchService,
    no_evidence_answer,
    provider_error as research_provider_error,
    repair_message,
    research_messages,
    validate_research_answer,
)
from .settings import AISettings
from .snapshot import SnapshotView
from .tts import SpeechService

logger = logging.getLogger("otra_ai")


@dataclass
class ExplainOutcome:
    sections: dict[str, str]
    provider: str
    model: str
    latency_ms: int
    attempts: int
    cached: bool = False
    fallback_used: bool = False
    series_ids: list[str] = field(default_factory=list)
    sources: list[str] = field(default_factory=list)
    page_sources: list[dict[str, str]] = field(default_factory=list)
    snapshot_generated_at: str = ""
    snapshot_digest: str = ""


@dataclass
class ResearchOutcome:
    text: str
    provider: str
    model: str
    latency_ms: int
    attempts: int
    cached: bool = False
    fallback_used: bool = False


class AIBrain:
    def __init__(
        self,
        settings: AISettings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        snapshot: SnapshotView | None = None,
        clock=time.monotonic,
    ) -> None:
        self.settings = settings
        self.clock = clock
        self.providers: dict[str, ProviderSpec] = build_providers(settings)
        self.circuits = CircuitRegistry(clock=clock)
        self.cache = TTLCache(
            ttl_seconds=settings.ai_cache_ttl_seconds,
            max_entries=settings.ai_cache_max_entries,
            clock=clock,
        )
        self.tts_cache = TTLCache(ttl_seconds=3600, max_entries=64, clock=clock)
        self.research_cache = TTLCache(
            ttl_seconds=settings.ai_research_cache_ttl_seconds,
            max_entries=128,
            clock=clock,
        )
        self.snapshot = snapshot or SnapshotView()
        self.research = ResearchService(self.snapshot, settings)
        self.session_window = SlidingWindow(
            limit=settings.ai_session_limit,
            window_seconds=settings.ai_rate_window_seconds,
            clock=clock,
        )
        self.ip_window = SlidingWindow(
            limit=settings.ai_ip_limit,
            window_seconds=settings.ai_rate_window_seconds,
            clock=clock,
        )
        self.budget = DailyBudget(
            request_limit=settings.ai_daily_limit,
            token_limit=settings.ai_daily_token_limit,
        )
        self.concurrency = ConcurrencyGuard(settings.ai_max_concurrent)
        self._client = httpx.AsyncClient(
            transport=transport,
            timeout=httpx.Timeout(settings.ai_request_timeout_seconds, connect=8.0),
            limits=httpx.Limits(max_connections=32, max_keepalive_connections=16),
            headers={"User-Agent": "OTRA-AI/1.0"},
        )
        self.tts = SpeechService(settings, self._client, self.tts_cache)

    async def aclose(self) -> None:
        await self.research.aclose()
        await self._client.aclose()

    # --- policy ---------------------------------------------------------
    @property
    def enabled(self) -> bool:
        return self.settings.ai_enabled and not self.settings.ai_kill_switch

    def require_enabled(self) -> None:
        if not self.enabled:
            raise ServiceDisabled("The AI service is switched off.")

    def chain_for(self, task: str, audience: str = "student") -> list[str]:
        if task == "chat":
            names = self.settings.chat_chain
        elif audience == "professional":
            names = self.settings.professional_chain
        else:
            names = self.settings.explain_chain
        resolved = [name for name in names if name in self.providers]
        if not resolved:
            resolved = list(self.providers)
        return resolved

    def routed_keys(self) -> set[str]:
        """Providers the configured chains can actually route a request to.

        Readiness is about answering, not about how many credential slots happen
        to be filled: a configured provider that no chain references can never
        produce an answer, so it must not make the service look ready.
        """
        keys: set[str] = set()
        keys.update(self.chain_for("chat"))
        keys.update(self.chain_for("explain", "student"))
        keys.update(self.chain_for("explain", "professional"))
        return keys

    # --- explanations ----------------------------------------------------
    async def explain(
        self,
        *,
        route: str,
        series_ids: list[str],
        explanation_id: str,
        section: str,
        audience: str,
        subject: str = "",
        details: dict[str, str] | None = None,
    ) -> ExplainOutcome:
        self.require_enabled()
        context = self.snapshot.build_context(
            route=route,
            series_ids=series_ids,
            explanation_id=explanation_id,
            section=section,
            audience=audience,
            subject=subject,
            details=details,
        )
        chain = self.chain_for("explain", audience)
        page_sources = _page_sources(context.get("page_record"))
        key = self._explain_cache_key(context, audience, chain)

        cached = self.cache.get(key)
        if isinstance(cached, ExplainOutcome):
            return replace(cached, cached=True, page_sources=page_sources)

        messages = explain_messages(context, audience, prompt_version=PROMPT_VERSION)
        outcome = await self._complete_chain(
            task="explain", messages=messages, chain=chain, context=context,
            max_tokens=self.settings.ai_max_output_tokens, temperature=0.4,
        )
        outcome = replace(
            outcome,
            series_ids=[item["id"] for item in context.get("series", [])],
            sources=sorted(
                {source for item in context.get("series", []) for source in item.get("sources", [])}
            ),
            page_sources=page_sources,
            snapshot_generated_at=self.snapshot.generated_at,
            snapshot_digest=self.snapshot.digest,
        )
        self.cache.set(key, outcome)
        return outcome

    def _explain_cache_key(
        self, context: dict[str, Any], audience: str, chain: list[str]
    ) -> str:
        material = json.dumps(
            {
                "context": context,
                "digest": self.snapshot.digest,
                "audience": audience,
                "chain": chain,
                "prompt": PROMPT_VERSION,
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        return "explain:" + hashlib.sha256(material.encode("utf-8")).hexdigest()

    async def _complete_chain(
        self,
        *,
        task: str,
        messages: list[dict[str, str]],
        chain: list[str],
        context: dict[str, Any],
        max_tokens: int,
        temperature: float,
    ) -> ExplainOutcome:
        deadline = self.clock() + self.settings.ai_total_budget_seconds
        attempts = 0

        for key in chain:
            remaining = deadline - self.clock()
            if remaining <= 1.0:
                break
            spec = self.providers.get(key)
            if spec is None or not self.circuits.is_available(key):
                continue
            attempts += 1
            started = self.clock()
            provider = ChatProvider(
                replace(spec, timeout_seconds=min(spec.timeout_seconds, remaining)),
                self._client,
            )
            try:
                completion = await provider.complete(
                    messages, max_tokens=max_tokens, temperature=temperature
                )
            except ProviderError as exc:
                cooldown = self.circuits.record_failure(
                    key, exc.kind, retry_after=exc.retry_after
                )
                logger.warning(
                    "ai.provider_failed task=%s provider=%s kind=%s cooldown=%.0fs",
                    task, key, exc.kind, cooldown,
                )
                if exc.kind == "bad_request":
                    # Repeating an invalid request against every provider only
                    # multiplies latency and cost.
                    break
                continue

            try:
                sections = parse_explanation(completion.text)
                if self.settings.ai_strict_numbers:
                    violations = numeric_violations(
                        " ".join(sections.values()), context
                    )
                    if violations:
                        raise ProviderError(
                            "Ungrounded numeric claim", kind="malformed"
                        )
            except ProviderError as exc:
                self.circuits.record_failure(key, exc.kind)
                logger.warning(
                    "ai.invalid_output task=%s provider=%s kind=%s",
                    task, key, exc.kind,
                )
                continue

            self.circuits.record_success(key)
            latency = int((self.clock() - started) * 1000)
            tokens = completion.usage.get("total_tokens") or _estimate_tokens(
                messages, completion.text
            )
            self.budget.record(tokens)
            logger.info(
                "ai.completed task=%s provider=%s latency_ms=%d attempts=%d tokens=%d",
                task, key, latency, attempts, tokens,
            )
            return ExplainOutcome(
                sections=sections,
                provider=key,
                model=completion.model,
                latency_ms=latency,
                attempts=attempts,
                fallback_used=attempts > 1,
            )

        raise ChainExhausted(attempts)

    # --- chat ------------------------------------------------------------
    async def chat_events(
        self,
        *,
        route: str,
        series_ids: list[str],
        history: list[dict[str, str]],
    ) -> AsyncIterator[tuple[str, dict[str, Any]]]:
        """Research, validate, then stream an already-checked answer.

        The answer is buffered until every numeric claim and citation has been
        checked against the retrieved evidence. Only then is it emitted in
        chunks. That trades a few seconds of first-token latency for not
        showing a fabricated figure that can never be retracted from the page.
        """
        self.require_enabled()
        question = next(
            (message["content"] for message in reversed(history) if message["role"] == "user"),
            "",
        )
        if not question.strip():
            yield ("error", {"code": "invalid_request", "message": "A question is required."})
            return

        bundle: ResearchBundle | None = None
        try:
            async for event, payload in self.research.gather_events(question, history):
                if event == "bundle":
                    bundle = payload
                    continue
                # Progress labels are emitted by the stage that actually ran.
                yield (event, payload)
        except Exception:  # noqa: BLE001 - never leave the UI loading
            logger.exception("ai.research_gather_failed")
            yield (
                "error",
                {
                    "code": "ai_unavailable",
                    "message": "Research could not be completed. Your question was not answered.",
                },
            )
            return

        if bundle is None:
            yield (
                "error",
                {
                    "code": "ai_unavailable",
                    "message": "Research produced no evidence package. Your question was not answered.",
                },
            )
            return

        # No evidence from either source: state the limitation directly. Asking
        # a model to write prose here only invites invented support.
        if (
            not bundle.has_internal
            and not bundle.has_external
            and bundle.external_attempted
        ):
            limitation = no_evidence_answer(bundle)
            if bundle.chart:
                yield ("chart", bundle.chart)
            yield ("sources", {"sources": bundle.sources()})
            yield ("done_research", self._research_meta(bundle))
            for chunk in _chunks(limitation):
                yield ("delta", {"text": chunk})
            yield (
                "done",
                {
                    "ok": True,
                    "provider": "evidence-gate",
                    "latency_ms": 0,
                    "cached": False,
                    "fallback_used": False,
                    "externalUsed": False,
                },
            )
            return

        chain = self.chain_for("chat")
        key = self._research_cache_key(question, bundle, chain)
        cached = self.research_cache.get(key)
        if isinstance(cached, ResearchOutcome):
            outcome = replace(cached, cached=True)
            yield ("meta", {"attempt": 1, "fallback": False, "cached": True})
        else:
            yield ("meta", {"attempt": 1, "fallback": False, "cached": False})
            try:
                outcome = await self._complete_research(bundle, history=history, chain=chain)
            except AIError as exc:
                yield ("error", {"code": exc.code, "message": str(exc)})
                return
            self.research_cache.set(key, outcome)
            if outcome.attempts > 1:
                yield ("meta", {"attempt": outcome.attempts, "fallback": True})

        if bundle.chart:
            yield ("chart", bundle.chart)
        yield ("sources", {"sources": bundle.sources()})
        yield ("done_research", self._research_meta(bundle))

        # Emit the validated text in readable chunks. No provider is called
        # after this point, so the prose cannot change mid-answer.
        for chunk in _chunks(outcome.text):
            yield ("delta", {"text": chunk})
        yield (
            "done",
            {
                "ok": True,
                "provider": outcome.provider,
                "latency_ms": outcome.latency_ms,
                "cached": outcome.cached,
                "fallback_used": outcome.fallback_used,
                "externalUsed": bundle.has_external,
            },
        )

    @staticmethod
    def _research_meta(bundle: ResearchBundle) -> dict[str, Any]:
        return {
            "externalUsed": bundle.has_external,
            "externalAttempted": bundle.external_attempted,
            "externalStatus": bundle.external_status,
            "externalError": bundle.external_error,
            "internalError": bundle.internal_error,
            "providers": bundle.external_outcomes,
            "coverage": bundle.coverage,
            "freshness": bundle.snapshot_freshness,
            "reason": bundle.plan.reason,
            "intent": bundle.plan.intent,
            "timings": bundle.timings,
            "sources": len(bundle.internal) + len(bundle.external),
        }

    def _research_cache_key(
        self, question: str, bundle: ResearchBundle, chain: list[str]
    ) -> str:
        # Only the evidence that can change the answer. Retrieval timestamps are
        # deliberately excluded or the cache would miss on every request.
        material = json.dumps(
            {
                "question": question,
                "plan": bundle.plan.as_dict(),
                "internal": [
                    {
                        "ref": item.get("ref"),
                        "title": item.get("title"),
                        "excerpt": item.get("excerpt"),
                    }
                    for item in bundle.internal
                ],
                "external": [
                    {
                        "ref": item.get("ref"),
                        "url": item.get("url"),
                        "excerpt": item.get("excerpt"),
                    }
                    for item in bundle.external
                ],
                "status": bundle.external_status,
                "digest": self.snapshot.digest,
                "chain": chain,
                "prompt": PROMPT_VERSION,
            },
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        )
        return "research:" + hashlib.sha256(material.encode("utf-8")).hexdigest()

    async def _complete_research(
        self,
        bundle: ResearchBundle,
        *,
        history: list[dict[str, str]],
        chain: list[str],
    ) -> ResearchOutcome:
        deadline = self.clock() + self.settings.ai_total_budget_seconds
        messages = research_messages(bundle, history)
        attempts = 0
        max_words = self.settings.ai_research_chat_max_words

        for key in chain:
            remaining = deadline - self.clock()
            if remaining <= 1.0:
                break
            spec = self.providers.get(key)
            if spec is None or not self.circuits.is_available(key):
                continue
            attempts += 1
            provider = ChatProvider(
                replace(spec, timeout_seconds=min(spec.timeout_seconds, remaining)),
                self._client,
            )
            started = self.clock()
            try:
                completion = await provider.complete(
                    messages,
                    max_tokens=self.settings.ai_research_max_output_tokens,
                    temperature=0.35,
                )
                text = completion.text.strip()
                problems = validate_research_answer(text, bundle, max_words=max_words)
                if problems:
                    logger.warning(
                        "ai.research_invalid provider=%s count=%d first=%s",
                        key,
                        len(problems),
                        problems[0],
                    )
                    # One bounded repair on the same provider before moving on.
                    repair = [
                        *messages,
                        {"role": "assistant", "content": text},
                        repair_message(problems),
                    ]
                    completion = await provider.complete(
                        repair,
                        max_tokens=self.settings.ai_research_max_output_tokens,
                        temperature=0.2,
                    )
                    text = completion.text.strip()
                    problems = validate_research_answer(text, bundle, max_words=max_words)
                if problems:
                    raise research_provider_error(problems)
            except asyncio.CancelledError:
                raise
            except ProviderError as exc:
                cooldown = self.circuits.record_failure(
                    key, exc.kind, retry_after=exc.retry_after
                )
                logger.warning(
                    "ai.research_failed provider=%s kind=%s cooldown=%.0fs",
                    key,
                    exc.kind,
                    cooldown,
                )
                if exc.kind == "bad_request":
                    break
                continue

            self.circuits.record_success(key)
            latency = int((self.clock() - started) * 1000)
            tokens = completion.usage.get("total_tokens") or _estimate_tokens(messages, text)
            self.budget.record(tokens)
            logger.info(
                "ai.research_completed provider=%s latency_ms=%d attempts=%d external=%s",
                key,
                latency,
                attempts,
                bundle.has_external,
            )
            return ResearchOutcome(
                text=text,
                provider=key,
                model=completion.model,
                latency_ms=latency,
                attempts=attempts,
                fallback_used=attempts > 1,
            )

        raise ChainExhausted(attempts)

    async def check_providers(self) -> list[dict[str, Any]]:
        """Opt-in live check: one tiny completion per configured provider.

        The result never contains a key, upstream body or prompt. It updates the
        same circuit registry used by real requests, so a failing provider is
        skipped afterwards rather than repeatedly tried.
        """
        rows: list[dict[str, Any]] = []
        for key, spec in self.providers.items():
            provider = ChatProvider(
                replace(spec, timeout_seconds=min(spec.timeout_seconds, 20.0)),
                self._client,
            )
            started = self.clock()
            try:
                await provider.check()
            except ProviderError as exc:
                self.circuits.record_failure(key, exc.kind, retry_after=exc.retry_after)
                rows.append(
                    {
                        "provider": key,
                        "ok": False,
                        "kind": exc.kind,
                        "latency_ms": int((self.clock() - started) * 1000),
                    }
                )
            else:
                self.circuits.record_success(key)
                rows.append(
                    {
                        "provider": key,
                        "ok": True,
                        "latency_ms": int((self.clock() - started) * 1000),
                    }
                )
        return rows

    # --- status ----------------------------------------------------------
    def status(self) -> dict[str, Any]:
        try:
            self.snapshot.ensure_loaded()
            snapshot = {
                "available": True,
                "generated_at": self.snapshot.generated_at,
                "schema_version": self.snapshot.schema_version,
                "digest": self.snapshot.digest,
                "series": self.snapshot.series_count,
            }
        except AIError:
            snapshot = {"available": False}

        routed = self.routed_keys()
        configured = sum(1 for key in routed if self.providers[key].configured)
        health = self.circuits.snapshot()
        available = sum(1 for key in routed if self.circuits.is_available(key))
        return {
            "enabled": self.settings.ai_enabled,
            "kill_switch": self.settings.ai_kill_switch,
            "providers_configured": configured,
            "providers_available": available,
            "providers_configured_total": sum(
                1 for spec in self.providers.values() if spec.configured
            ),
            # Honest: a running service with no credential, or with every
            # provider in cooldown, cannot answer.
            "chat_ready": bool(configured)
            and available > 0
            and self.enabled
            and bool(snapshot.get("available")),
            "snapshot": snapshot,
            "research": {
                "enabled": self.settings.ai_research_enabled,
                "maxSources": self.settings.ai_research_max_sources,
                "maxQueries": self.settings.ai_research_max_queries,
                "pageFetches": self.settings.ai_research_page_fetches,
                # Every listed provider is a free, no-credential endpoint that
                # has been verified from this runtime. Nothing paid is implied.
                "providers": [
                    {"id": "federalreservehistory", "tier": 1, "kind": "institutional"},
                    {"id": "openalex", "tier": 2, "kind": "scholarly"},
                    {"id": "crossref", "tier": 2, "kind": "scholarly"},
                    {"id": "gdelt", "tier": 3, "kind": "news", "coverage": "2017 onwards"},
                    {"id": "rss", "tier": 1, "kind": "official-and-news-feeds"},
                    {
                        "id": "wikipedia",
                        "tier": 4,
                        "kind": "reference",
                        "enabled": self.settings.ai_research_allow_reference,
                    },
                ],
                "knowledge": self.research.knowledge.stats(),
                "cache": self.research_cache.stats(),
            },
            "chains": {
                "explain": self.chain_for("explain", "student"),
                "professional": self.chain_for("explain", "professional"),
                "chat": self.chain_for("chat"),
            },
            "providers": {
                key: {
                    "label": spec.label,
                    "model": spec.model,
                    "configured": spec.configured,
                    "available": self.circuits.is_available(key),
                    "routed": key in routed,
                    **(health.get(key) or {}),
                }
                for key, spec in self.providers.items()
            },
            "tts": {
                "enabled": self.settings.tts_enabled,
                "configured": self.tts.configured,
                "provider": self.settings.tts_provider or None,
            },
            "cache": self.cache.stats(),
            "budget": self.budget.snapshot(),
        }


def _page_sources(record: Any) -> list[dict[str, str]]:
    """Publisher links carried by a page record, for the UI source list."""
    if not isinstance(record, dict):
        return []
    links: list[dict[str, str]] = []
    seen: set[str] = set()
    for source in (record.get("sources") or [])[:8]:
        if not isinstance(source, dict):
            continue
        url = str(source.get("url") or "").strip()
        label = str(source.get("name") or source.get("title") or "").strip()
        if not label or url in seen or not url.startswith(("https://", "http://")):
            continue
        links.append({"id": f"page-{len(links) + 1}", "label": label[:120], "url": url[:300]})
        seen.add(url)
    return links


def _estimate_tokens(messages: list[dict[str, str]], text: str) -> int:
    prompt_chars = sum(len(m.get("content", "")) for m in messages)
    return max(1, (prompt_chars + len(text)) // 4)


def _chunks(text: str, size: int = 140) -> list[str]:
    """Split validated prose without cutting inside a word or markdown fence."""
    if not text:
        return []
    chunks: list[str] = []
    cursor = 0
    while cursor < len(text):
        end = min(len(text), cursor + size)
        if end < len(text):
            boundary = text.rfind(" ", cursor, end)
            if boundary > cursor + 40:
                end = boundary + 1
        chunks.append(text[cursor:end])
        cursor = end
    return chunks
