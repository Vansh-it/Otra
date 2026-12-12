"""AI runtime tests. Every provider call is mocked; no credential is required."""

from __future__ import annotations

import asyncio
import json
from contextlib import contextmanager
from pathlib import Path
from typing import Callable

import httpx
import pytest
from fastapi.testclient import TestClient

from otra_ai.app import create_app
from otra_ai.cache import TTLCache
from otra_ai.circuit import CircuitRegistry
from otra_ai.integrity import allowed_numbers, numeric_violations
from otra_ai.probe import probe
from otra_ai.providers import build_providers
from otra_ai.settings import AISettings
from otra_ai.snapshot import SnapshotView

BACKEND = Path(__file__).resolve().parents[1]
SNAPSHOT = json.loads((BACKEND / "snapshots" / "snapshot.json").read_text(encoding="utf-8"))

NEMOTRON = "nvidia/nemotron-3.5-bolt-e4b"
GPT_OSS = "openai/gpt-oss-20b"
MISTRAL = "mistralai/mistral-large-4-1t-a52b"
STEP = "stepfun-ai/step-5-preview"
MUSE = "meta/muse-glimmer-30b"

SESSION = {"X-OTRA-Session": "test-session-0001"}

EXPLANATION = {
    "main": "A plain explanation of the section using only the published context.",
    "whatThisShows": "The published view and what it measures.",
    "whyItMatters": "Why this matters for the wider economy.",
    "whatToNotice": "Which direction and what to monitor next.",
    "keyTakeaway": "One sentence to remember.",
    "caveats": "A dated snapshot; no live data and no forecast.",
}


def explain_text(**overrides: str) -> str:
    payload = dict(EXPLANATION)
    payload.update(overrides)
    return json.dumps(payload)


def make_settings(**overrides) -> AISettings:
    base = {
        "_env_file": None,
        "ai_enabled": True,
        "ai_kill_switch": False,
        "ai_strict_numbers": True,
        "ai_research_enabled": False,
        "ai_total_budget_seconds": 10.0,
        "ai_request_timeout_seconds": 5.0,
        "ai_cache_ttl_seconds": 60,
        "ai_session_limit": 100,
        "ai_ip_limit": 100,
        "ai_daily_limit": 1000,
        "nvidia_api_key_mistral_large": "key-mistral",
        "nvidia_api_key_nemotron_bolt": "key-nemotron",
        "nvidia_api_key_step_preview": "key-step",
        "nvidia_api_key_muse_oss": "key-muse",
        "nvidia_api_key_gpt_oss": "key-gpt",
        "openrouter_api_key": "",
        "openrouter_model": "",
    }
    base.update(overrides)
    return AISettings(**base)


class Upstream:
    """Mock transport with per-model behaviours and a call log."""

    def __init__(self, behaviours: dict[str, Callable[[httpx.Request], httpx.Response]] | None = None):
        self.behaviours = behaviours or {}
        self.calls: list[str] = []
        self.requests: list[dict] = []
        self.default: Callable[[httpx.Request], httpx.Response] = lambda _: httpx.Response(500)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content or b"{}")
        model = str(body.get("model") or "")
        self.calls.append(model)
        self.requests.append({"url": str(request.url), "body": body, "headers": dict(request.headers)})
        behaviour = self.behaviours.get(model, self.default)
        return behaviour(request)


def ok(text: str | None = None) -> Callable[[httpx.Request], httpx.Response]:
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "model": body["model"],
                "choices": [{"message": {"content": text if text is not None else explain_text()}}],
                "usage": {"total_tokens": 80},
            },
        )

    return handler


def fail(status: int, headers: dict[str, str] | None = None):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            status,
            headers=headers or {},
            json={"error": "upstream detail that must not leak"},
        )

    return handler


class _FailingStream(httpx.AsyncByteStream):
    async def __aiter__(self):
        yield b'data: {"choices":[{"delta":{"content":"Partial"}}]}\n\n'
        raise httpx.ReadError("stream dropped")


def sse_stream(text: str):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=(
                'data: {"choices":[{"delta":{"content":"' + text + '"}}]}\n\n'
                "data: [DONE]\n\n"
            ).encode(),
        )

    return handler


@contextmanager
def client_for(upstream: Upstream, settings: AISettings | None = None, **kwargs):
    app = create_app(
        settings or make_settings(),
        transport=httpx.MockTransport(upstream),
        **kwargs,
    )
    with TestClient(app) as client:
        yield client


def explain_body(**overrides) -> dict:
    body = {
        "id": "observatory.summary",
        "route": "/",
        "section": "Summary",
        "audience": "student",
        "series": [],
    }
    body.update(overrides)
    return body


def test_status_reports_configuration_without_secrets() -> None:
    with client_for(Upstream()) as client:
        response = client.get("/api/v1/ai/status")
        assert response.status_code == 200
        text = response.text
        assert "key-nemotron" not in text
        assert "key-mistral" not in text
        body = response.json()
        assert body["providers"]["nemotron_bolt"]["configured"] is True
        assert body["snapshot"]["series"] == 60
        assert body["snapshot"]["digest"].startswith("ebd30943")


def test_health_and_readiness() -> None:
    with client_for(Upstream()) as client:
        assert client.get("/healthz").json() == {"status": "ok"}
        ready = client.get("/readyz")
        assert ready.status_code == 200
        assert ready.json()["providers_configured"] == 5


def test_readiness_degrades_without_snapshot(tmp_path) -> None:
    missing = SnapshotView(path=tmp_path / "none.json", manifest=tmp_path / "none-manifest.json")
    with client_for(Upstream(), snapshot=missing) as client:
        assert client.get("/readyz").status_code == 503
        response = client.post("/api/v1/ai/explain", headers=SESSION, json=explain_body())
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "snapshot_unavailable"


def test_success_stops_the_chain_immediately() -> None:
    upstream = Upstream({NEMOTRON: ok()})
    with client_for(upstream) as client:
        response = client.post("/api/v1/ai/explain", headers=SESSION, json=explain_body())
        assert response.status_code == 200
        body = response.json()
        assert body["meta"]["provider"] == "nemotron_bolt"
        assert body["meta"]["fallback_used"] is False
        assert body["explanation"]["main"] == EXPLANATION["main"]
        assert upstream.calls == [NEMOTRON]


def test_failure_falls_back_to_the_next_provider() -> None:
    upstream = Upstream({NEMOTRON: fail(500), GPT_OSS: ok()})
    with client_for(upstream) as client:
        response = client.post("/api/v1/ai/explain", headers=SESSION, json=explain_body())
        assert response.status_code == 200
        assert response.json()["meta"]["provider"] == "gpt_oss"
        assert response.json()["meta"]["fallback_used"] is True
        assert upstream.calls == [NEMOTRON, GPT_OSS]


def test_all_providers_failing_returns_safe_503() -> None:
    upstream = Upstream()  # every model returns 500
    with client_for(upstream) as client:
        response = client.post("/api/v1/ai/explain", headers=SESSION, json=explain_body())
        assert response.status_code == 503
        body = response.json()
        assert body["error"]["code"] == "ai_unavailable"
        assert "upstream detail" not in response.text
        assert "Traceback" not in response.text
        assert "key-" not in response.text
        assert len(upstream.calls) == 5


def test_bad_request_aborts_rather_than_repeating() -> None:
    upstream = Upstream({NEMOTRON: fail(400), GPT_OSS: ok()})
    with client_for(upstream) as client:
        response = client.post("/api/v1/ai/explain", headers=SESSION, json=explain_body())
        assert response.status_code == 503
        assert upstream.calls == [NEMOTRON]


def test_auth_failure_opens_the_circuit_for_later_requests() -> None:
    upstream = Upstream({NEMOTRON: fail(401), GPT_OSS: ok()})
    with client_for(upstream) as client:
        assert client.post("/api/v1/ai/explain", headers=SESSION, json=explain_body()).status_code == 200
        second = client.post(
            "/api/v1/ai/explain", headers=SESSION, json=explain_body(section="Second look")
        )
        assert second.status_code == 200
        assert upstream.calls.count(NEMOTRON) == 1
        assert upstream.calls.count(GPT_OSS) == 2


def test_rate_limit_skips_to_next_provider_bounded() -> None:
    upstream = Upstream({NEMOTRON: fail(429, {"retry-after": "2"}), GPT_OSS: ok()})
    with client_for(upstream) as client:
        response = client.post("/api/v1/ai/explain", headers=SESSION, json=explain_body())
        assert response.status_code == 200
        assert response.json()["meta"]["provider"] == "gpt_oss"


def test_malformed_json_is_rejected_and_next_provider_tried() -> None:
    upstream = Upstream({NEMOTRON: ok("not json at all"), GPT_OSS: ok()})
    with client_for(upstream) as client:
        response = client.post("/api/v1/ai/explain", headers=SESSION, json=explain_body())
        assert response.status_code == 200
        assert response.json()["meta"]["provider"] == "gpt_oss"


def test_empty_response_is_rejected() -> None:
    upstream = Upstream({NEMOTRON: ok(""), GPT_OSS: ok()})
    with client_for(upstream) as client:
        response = client.post("/api/v1/ai/explain", headers=SESSION, json=explain_body())
        assert response.json()["meta"]["provider"] == "gpt_oss"


def test_invented_number_is_rejected() -> None:
    upstream = Upstream(
        {NEMOTRON: ok(explain_text(main="Inflation is exactly 41.7 percent.")), GPT_OSS: ok()}
    )
    with client_for(upstream) as client:
        response = client.post("/api/v1/ai/explain", headers=SESSION, json=explain_body())
        assert response.status_code == 200
        assert response.json()["meta"]["provider"] == "gpt_oss"
        assert upstream.calls == [NEMOTRON, GPT_OSS]


def test_grounded_number_from_snapshot_is_accepted() -> None:
    series = next(s for s in SNAPSHOT["series"] if s["id"] == "us.gdp_growth")
    latest = max(
        (p for p in series["points"] if p["status"] == "observed"),
        key=lambda p: p["date"],
    )
    value = f"{float(latest['value']):.1f}"
    upstream = Upstream({NEMOTRON: ok(explain_text(main=f"Real GDP growth was {value} percent."))})
    with client_for(upstream) as client:
        response = client.post(
            "/api/v1/ai/explain",
            headers=SESSION,
            json=explain_body(route="/economies/united-states"),
        )
        assert response.status_code == 200
        assert response.json()["meta"]["provider"] == "nemotron_bolt"


def test_context_is_built_from_the_route_and_validated_series() -> None:
    upstream = Upstream({NEMOTRON: ok()})
    with client_for(upstream) as client:
        response = client.post(
            "/api/v1/ai/explain",
            headers=SESSION,
            json=explain_body(route="/economies/united-states", series=["us.gdp_growth", "evil/../x"]),
        )
        assert response.status_code == 200
        assert "us.gdp_growth" in response.json()["context"]["series"]
        prompt = upstream.requests[0]["body"]["messages"][1]["content"]
        assert "us.gdp_growth" in prompt
        assert "evil/../x" not in prompt
        assert "NON-NEGOTIABLE RULES" in upstream.requests[0]["body"]["messages"][0]["content"]


def test_real_history_route_grounds_the_answer_and_exposes_dossier_sources() -> None:
    upstream = Upstream({NEMOTRON: ok()})
    with client_for(upstream) as client:
        response = client.post(
            "/api/v1/ai/explain",
            headers=SESSION,
            json=explain_body(
                id="history.dossier",
                route="/history/global-financial-crisis",
                section="Crisis dossier",
                subject="The global financial crisis",
            ),
        )
        assert response.status_code == 200
        prompt = upstream.requests[0]["body"]["messages"][1]["content"]
        assert "historical_event" in prompt
        assert "The global financial crisis" in prompt
        labels = [item["label"] for item in response.json()["context"]["sources"]]
        assert "Federal Reserve History — Global Financial Crisis" in labels


def test_historical_page_record_does_not_mix_in_current_overview_series() -> None:
    view = SnapshotView()
    context = view.build_context(
        route="/history/global-financial-crisis",
        series_ids=[],
        explanation_id="history.dossier",
        section="Crisis dossier",
        audience="teacher",
        subject="The global financial crisis",
    )
    assert context["page_record"]["kind"] == "historical_event"
    assert context["series"] == []
    assert context["scope"] == "page"
    assert any("No generic snapshot" in note for note in context["notes"])


def test_client_supplied_section_cannot_whitelist_numbers() -> None:
    upstream = Upstream({model: ok(explain_text(main="The reading is 42.")) for model in (NEMOTRON, GPT_OSS)})
    with client_for(upstream) as client:
        response = client.post(
            "/api/v1/ai/explain",
            headers=SESSION,
            json=explain_body(section="42 percent"),
        )
        assert response.status_code == 503


def test_explanations_are_cached_per_context_and_audience() -> None:
    upstream = Upstream({model: ok() for model in (NEMOTRON, GPT_OSS, MISTRAL, STEP, MUSE)})
    with client_for(upstream) as client:
        first = client.post("/api/v1/ai/explain", headers=SESSION, json=explain_body())
        second = client.post("/api/v1/ai/explain", headers=SESSION, json=explain_body())
        third = client.post(
            "/api/v1/ai/explain",
            headers=SESSION,
            json=explain_body(audience="professional"),
        )
        assert first.json()["meta"]["cached"] is False
        assert second.json()["meta"]["cached"] is True
        assert third.json()["meta"]["cached"] is False
        assert upstream.calls == [NEMOTRON, MISTRAL]


def test_session_rate_limit() -> None:
    upstream = Upstream({NEMOTRON: ok()})
    with client_for(upstream, settings=make_settings(ai_session_limit=1)) as client:
        assert client.post("/api/v1/ai/explain", headers=SESSION, json=explain_body()).status_code == 200
        blocked = client.post("/api/v1/ai/explain", headers=SESSION, json=explain_body())
        assert blocked.status_code == 429
        assert blocked.json()["error"]["code"] == "rate_limited"


def test_kill_switch_disables_every_endpoint() -> None:
    with client_for(Upstream(), settings=make_settings(ai_kill_switch=True)) as client:
        response = client.post("/api/v1/ai/explain", headers=SESSION, json=explain_body())
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "ai_disabled"


def test_session_header_is_required() -> None:
    with client_for(Upstream()) as client:
        response = client.post("/api/v1/ai/explain", json=explain_body())
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "invalid_request"


def test_cors_allows_only_configured_origins() -> None:
    with client_for(Upstream()) as client:
        allowed = client.get("/healthz", headers={"Origin": "http://localhost:4173"})
        denied = client.get("/healthz", headers={"Origin": "https://evil.example"})
        assert allowed.headers.get("access-control-allow-origin") == "http://localhost:4173"
        assert "access-control-allow-origin" not in denied.headers


def test_oversized_body_is_rejected() -> None:
    with client_for(Upstream(), settings=make_settings(ai_max_request_bytes=600)) as client:
        response = client.post(
            "/api/v1/ai/explain",
            headers=SESSION,
            json=explain_body(section="x" * 2000),
        )
        assert response.status_code == 413


def test_provider_specific_parameters_are_not_sent() -> None:
    upstream = Upstream({NEMOTRON: ok()})
    with client_for(upstream) as client:
        client.post("/api/v1/ai/explain", headers=SESSION, json=explain_body())
        payload = upstream.requests[0]["body"]
        assert payload["stream"] is False
        assert payload["max_tokens"] == 900
        assert "reasoning_effort" not in payload
        assert "chat_template_kwargs" not in payload
        assert "seed" not in payload


def test_professional_audience_uses_its_own_chain() -> None:
    upstream = Upstream({MISTRAL: ok(), NEMOTRON: ok()})
    settings = make_settings(ai_professional_chain="mistral_large,nemotron_bolt")
    with client_for(upstream, settings=settings) as client:
        response = client.post(
            "/api/v1/ai/explain",
            headers=SESSION,
            json=explain_body(audience="professional"),
        )
        assert response.status_code == 200
        assert response.json()["meta"]["provider"] == "mistral_large"
        assert upstream.calls == [MISTRAL]


def test_chat_streams_and_completes() -> None:
    answer = (
        "OTRA publishes a dated snapshot of economic and market series, with a named source "
        "and the observation date for every value."
    )
    upstream = Upstream({NEMOTRON: ok(answer)})
    with client_for(upstream) as client:
        response = client.post(
            "/api/v1/ai/chat",
            headers=SESSION,
            json={
                "messages": [{"role": "user", "content": "What does the latest US inflation reading show?"}],
                "route": "/economies/united-states",
            },
        )
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        assert "event: phase" in response.text
        assert "event: sources" in response.text
        assert "event: done_research" in response.text
        assert "event: delta" in response.text
        assert answer[:40] in response.text
        assert "event: done" in response.text
        # The answer is checked before any prose is emitted: no partial text
        # precedes the validated delta stream.
        assert response.text.index("event: done_research") < response.text.index("event: delta")


def test_chat_falls_back_when_the_first_answer_fails_validation() -> None:
    # A short answer cannot pass evidence validation. The Brain repairs once on
    # the same provider, then moves to the next provider without ever showing
    # the invalid text to the reader.
    upstream = Upstream(
        {
            NEMOTRON: ok("Too short."),
            GPT_OSS: ok(
                "The published record links each observation to its source and date, so an "
                "answer can be checked line by line."
            ),
        }
    )
    settings = make_settings(ai_chat_chain="nemotron_bolt,gpt_oss")
    with client_for(upstream, settings=settings) as client:
        response = client.post(
            "/api/v1/ai/chat",
            headers=SESSION,
            json={"messages": [{"role": "user", "content": "Explain the yield curve."}]},
        )
        assert response.status_code == 200
        body = response.text
        assert "Too short." not in body
        assert "event: reset" not in body
        assert '"fallback": true' in body
        assert "event: delta" in body
        assert "event: done" in body
        assert upstream.calls.count(NEMOTRON) == 2  # original + one bounded repair
        assert GPT_OSS in upstream.calls


def test_chat_rejects_assistant_as_last_message() -> None:
    with client_for(Upstream()) as client:
        response = client.post(
            "/api/v1/ai/chat",
            headers=SESSION,
            json={"messages": [{"role": "assistant", "content": "I spoke last."}]},
        )
        assert response.status_code == 422


def test_tts_unavailable_when_not_configured() -> None:
    with client_for(Upstream()) as client:
        response = client.post(
            "/api/v1/ai/speech", headers=SESSION, json={"text": "Listen to this."}
        )
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "tts_unavailable"


def test_tts_generates_and_caches_audio() -> None:
    def audio(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, content=b"ID3fakeaudio", headers={"content-type": "audio/mpeg"}
        )

    settings = make_settings(
        tts_enabled=True,
        tts_base_url="https://tts.example/v1",
        tts_model="tts-1",
        tts_voice_id="voice-a",
        tts_api_key="tts-key",
    )
    upstream = Upstream({"tts-1": audio})
    with client_for(upstream, settings=settings) as client:
        first = client.post("/api/v1/ai/speech", headers=SESSION, json={"text": "Listen to this."})
        second = client.post("/api/v1/ai/speech", headers=SESSION, json={"text": "Listen to this."})
        assert first.status_code == 200
        assert first.content == b"ID3fakeaudio"
        assert first.headers["content-type"].startswith("audio/mpeg")
        assert second.content == b"ID3fakeaudio"
        assert upstream.calls.count("tts-1") == 1


def test_openrouter_requires_an_explicit_model() -> None:
    without = build_providers(make_settings(openrouter_api_key="or-key", openrouter_model=""))
    with_model = build_providers(
        make_settings(openrouter_api_key="or-key", openrouter_model="vendor/model")
    )
    assert "openrouter" not in without
    assert with_model["openrouter"].model == "vendor/model"


def test_settings_mask_secrets() -> None:
    settings = make_settings()
    assert "key-nemotron" not in repr(settings)
    assert settings.provider_keys()["nemotron_bolt"] == "key-nemotron"
    assert settings.configured_provider_slots()["openrouter"] is False


def test_circuit_breaker_cooldowns_and_recovers() -> None:
    now = [0.0]
    registry = CircuitRegistry(clock=lambda: now[0])
    registry.record_failure("model", "auth")
    assert registry.is_available("model") is False
    now[0] = 901.0
    assert registry.is_available("model") is True
    registry.record_success("model")
    assert registry.state("model").failures == 0


def test_cache_expires() -> None:
    now = [0.0]
    cache = TTLCache(ttl_seconds=10, max_entries=4, clock=lambda: now[0])
    cache.set("k", "v")
    assert cache.get("k") == "v"
    now[0] = 11.0
    assert cache.get("k") is None


def test_numeric_guard_allows_rounded_context_values_only() -> None:
    context = {"series": [{"value": 2.437, "latest": {"date": "2025-12-31"}}]}
    strings, _ = allowed_numbers(context)
    assert "2.4" in strings
    assert numeric_violations("Growth was 2.4% in 2025.", context) == []
    assert numeric_violations("Growth was 9.1%.", context) == ["9.1"]
    assert numeric_violations("There are 3 channels.", context) == []


def test_one_shared_nvidia_key_configures_every_slot() -> None:
    settings = make_settings(
        nvidia_api_key="shared-key",
        nvidia_api_key_mistral_large="",
        nvidia_api_key_nemotron_bolt="",
        nvidia_api_key_step_preview="",
        nvidia_api_key_muse_oss="",
        nvidia_api_key_gpt_oss="",
    )
    providers = build_providers(settings)
    assert set(providers) == {
        "nemotron_bolt",
        "gpt_oss",
        "mistral_large",
        "step_preview",
        "muse_glimmer",
    }
    assert all(spec.api_key == "shared-key" for spec in providers.values())
    assert "shared-key" not in repr(providers)


def test_slot_key_wins_over_the_shared_key() -> None:
    settings = make_settings(nvidia_api_key="shared-key", nvidia_api_key_gpt_oss="")
    providers = build_providers(settings)
    assert providers["nemotron_bolt"].api_key == "key-nemotron"
    assert providers["gpt_oss"].api_key == "shared-key"


def test_readiness_is_degraded_without_a_provider() -> None:
    settings = make_settings(
        nvidia_api_key="",
        nvidia_api_key_mistral_large="",
        nvidia_api_key_nemotron_bolt="",
        nvidia_api_key_step_preview="",
        nvidia_api_key_muse_oss="",
        nvidia_api_key_gpt_oss="",
    )
    assert build_providers(settings) == {}
    with client_for(Upstream(), settings=settings) as client:
        assert client.get("/healthz").status_code == 200
        ready = client.get("/readyz")
        assert ready.status_code == 503
        assert ready.json()["reason"] == "no_provider_configured"
        assert ready.json()["providers_configured"] == 0
        status = client.get("/api/v1/ai/status").json()
        assert status["providers_configured"] == 0
        assert status["chat_ready"] is False


def test_status_reports_readiness_with_a_provider() -> None:
    with client_for(Upstream()) as client:
        status = client.get("/api/v1/ai/status").json()
        assert status["providers_configured"] == 5
        assert status["chat_ready"] is True


def test_research_prompt_carries_evidence_rules_not_route_prose() -> None:
    upstream = Upstream({GPT_OSS: ok("OTRA publishes dated observations and a named source for each value.")})
    settings = make_settings(ai_chat_chain="gpt_oss")
    with client_for(upstream, settings=settings) as client:
        response = client.post(
            "/api/v1/ai/chat",
            headers=SESSION,
            json={
                "messages": [{"role": "user", "content": "What does OTRA publish?"}],
                "route": "/research",
            },
        )
        assert response.status_code == 200
        assert "event: done" in response.text
        prompt = upstream.requests[0]["body"]["messages"][0]["content"]
        assert "OTRA research assistant" in prompt
        assert "EVIDENCE" in prompt
        assert "OTRA_INTERNAL" in prompt
        assert "EXTERNAL_WEB" in prompt
        assert "Never invent a figure" in prompt
        # Route prose is no longer injected as evidence.
        assert "headline overview" not in prompt


def _probe_handler(request: httpx.Request) -> httpx.Response:
    if request.url.path.endswith("/models"):
        return httpx.Response(
            200,
            json={"data": [{"id": model} for model in (NEMOTRON, GPT_OSS, MISTRAL, STEP)]},
        )
    body = json.loads(request.content)
    if body["model"] == MISTRAL:
        return httpx.Response(401, json={"error": "not entitled"})
    return httpx.Response(200, json={"choices": [{"message": {"content": "OK"}}]})


def test_probe_reports_catalog_and_live_availability() -> None:
    result = asyncio.run(
        probe(make_settings(), live=True, transport=httpx.MockTransport(_probe_handler))
    )
    rows = {row["slot"]: row for row in result["providers"]}
    assert rows["nemotron_bolt"]["catalog"] == "listed"
    assert rows["nemotron_bolt"]["live"] == "ok"
    assert rows["nemotron_bolt"]["usable"] is True
    assert rows["mistral_large"]["live"] == "auth"
    assert rows["mistral_large"]["usable"] is False
    assert rows["muse_glimmer"]["catalog"] == "missing"
    assert rows["muse_glimmer"]["usable"] is False
    assert "key-" not in json.dumps(result)


def test_probe_without_credentials_reports_nothing_configured() -> None:
    settings = make_settings(
        nvidia_api_key="",
        nvidia_api_key_mistral_large="",
        nvidia_api_key_nemotron_bolt="",
        nvidia_api_key_step_preview="",
        nvidia_api_key_muse_oss="",
        nvidia_api_key_gpt_oss="",
    )
    result = asyncio.run(probe(settings, transport=httpx.MockTransport(_probe_handler)))
    assert result["configured"] == 0
    assert result["usable"] == []
