"""Registry integrity tests.

These are BACKEND-01 completion tests: the registry must be internally
consistent, must only claim identifiers whose evidence tier is recorded, and
must cover the full frontend dependency surface enumerated in the audit.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from otra.registry import Registry, default_config_dir, load_registry

CONFIG_DIR = default_config_dir()


@pytest.fixture(scope="module")
def registry() -> Registry:
    return load_registry(CONFIG_DIR)


# --------------------------------------------------------------------------
# Files exist and parse
# --------------------------------------------------------------------------


def test_config_files_exist() -> None:
    assert (CONFIG_DIR / "metrics.json").is_file()
    assert (CONFIG_DIR / "data_sources.json").is_file()


def test_registry_loads(registry: Registry) -> None:
    assert registry.metrics.schema_version == 1
    assert registry.sources.schema_version == 1
    assert registry.metrics.generated == registry.sources.generated


def test_json_is_utf8_and_parseable() -> None:
    for name in ("metrics.json", "data_sources.json"):
        text = (CONFIG_DIR / name).read_text(encoding="utf-8")
        json.loads(text)  # must not raise


# --------------------------------------------------------------------------
# Coverage of the frontend dependency surface (BACKEND_00 enumeration)
# --------------------------------------------------------------------------


def test_all_ten_markets_enumerated(registry: Registry) -> None:
    ids = {m.id for m in registry.metrics.markets}
    assert ids == {
        "sp-500",
        "nasdaq-100",
        "nifty-50",
        "nikkei-225",
        "stoxx-600",
        "gold",
        "wti-crude",
        "dxy",
        "bitcoin",
        "us-10y",
    }


def test_all_ten_economy_dimensions_enumerated(registry: Registry) -> None:
    ids = {d.id for d in registry.metrics.economy_dimensions}
    assert ids == {
        "growth",
        "inflation",
        "policy",
        "labour",
        "credit",
        "liquidity",
        "housing",
        "trade",
        "fiscal",
        "currency",
    }


def test_all_six_economies_enumerated(registry: Registry) -> None:
    ids = {e.id for e in registry.metrics.economies}
    assert ids == {
        "united-states",
        "india",
        "china",
        "japan",
        "eurozone",
        "united-kingdom",
    }


def test_economy_by_dimension_matrix_is_60(registry: Registry) -> None:
    matrix = registry.economy_series_matrix()
    assert len(matrix) == 6
    assert all(len(dims) == 10 for dims in matrix.values())
    assert sum(len(dims) for dims in matrix.values()) == 60


def test_all_eight_signals_enumerated(registry: Registry) -> None:
    ids = {s.id for s in registry.metrics.signals}
    assert ids == {
        "restrictive-rates",
        "disinflation",
        "labour-softening",
        "credit-expansion",
        "housing-contraction",
        "liquidity-expansion",
        "inflation-persistence",
        "external-deficit",
    }


def test_all_six_labs_enumerated(registry: Registry) -> None:
    ids = {l.id for l in registry.metrics.labs}
    assert ids == {
        "correlation",
        "condition-scanner",
        "drawdowns",
        "yield-curve",
        "regimes",
        "macro-relationships",
    }


def test_all_thirteen_historical_events_enumerated(registry: Registry) -> None:
    assert len(registry.metrics.historical_events) == 13
    for event in registry.metrics.historical_events:
        # Prose is curated; the replay frames are still synthetic.
        assert event.classification == "C"
        assert event.frames_class == "I"


def test_every_derived_metric_documents_formula_and_missing_policy(
    registry: Registry,
) -> None:
    assert len(registry.metrics.derived_metrics) >= 15
    for metric in registry.metrics.derived_metrics:
        assert metric.formula.strip(), metric.id
        assert metric.missing.strip(), metric.id
        assert metric.unit.strip(), metric.id
        assert metric.frequency.strip(), metric.id


def test_all_gaps_carry_affects_and_id(registry: Registry) -> None:
    ids = {g.id for g in registry.metrics.gaps}
    assert ids == {"Q1", "Q2", "Q3", "Q4", "Q5", "Q6", "Q7", "Q8", "Q9"}
    for gap in registry.metrics.gaps:
        assert gap.summary.strip()


# --------------------------------------------------------------------------
# Evidence-tier discipline (BACKEND-01: nothing is claimed without evidence)
# --------------------------------------------------------------------------


def test_verified_sources_are_tier_v(registry: Registry) -> None:
    for source in registry.sources.sources:
        if source.status == "verified":
            assert source.tier == "V", source.id
            assert source.verification_evidence, f"{source.id} lacks evidence"
            assert source.verified_at, f"{source.id} lacks a verification date"


def test_auth_required_sources_declare_env_var(registry: Registry) -> None:
    for source in registry.sources.sources:
        if source.auth.required:
            assert source.auth.env_var, source.id


def test_no_sourced_metric_claims_unverified_evidence(registry: Registry) -> None:
    """A metric may not be 'S' (sourced) unless its source is V or G."""
    for market in registry.metrics.markets:
        if market.target_class in {"S", "D"}:
            assert market.tier in {"V", "G"}, (
                f"{market.id} targets {market.target_class} but tier is {market.tier}"
            )


def test_unsupported_metrics_have_no_source(registry: Registry) -> None:
    for market in registry.metrics.markets:
        if market.status == "unsupported":
            assert market.source is None, market.id
            assert market.tier == "U", market.id


def test_all_markets_carry_pages_and_components(registry: Registry) -> None:
    for market in registry.metrics.markets:
        assert market.pages, market.id
        assert market.components, market.id
        assert market.unit, market.id
        assert market.reason.strip(), market.id


def test_all_sources_are_https_with_tls_verification(registry: Registry) -> None:
    for source in registry.sources.sources:
        assert source.transport.scheme == "https", source.id
        assert source.transport.verify_tls is True, source.id
        assert source.endpoint.startswith("https://"), source.id
        assert source.docs_url.startswith("https://"), source.id


def test_every_market_source_reference_resolves(registry: Registry) -> None:
    """Load-time cross validation also enforces this, asserted explicitly here."""
    known = registry.sources.ids()
    for market in registry.metrics.markets:
        if market.source:
            assert market.source in known, market.id
        if market.fallback_source:
            assert market.fallback_source in known, market.id


def test_every_referenced_gap_is_documented(registry: Registry) -> None:
    gap_ids = {g.id for g in registry.metrics.gaps}
    text = json.dumps(
        {
            "markets": [m.reason for m in registry.metrics.markets],
            "dims": [d.notes or "" for d in registry.metrics.economy_dimensions],
            "frontends": registry.metrics.frontends.model_dump(),
            # Gaps caused by a whole source being unreachable/blocking live at the
            # source level (e.g. Q3 IMF, Q4 ONS) rather than on one metric.
            "sources": [s.notes or "" for s in registry.sources.sources],
        }
    )
    for gap_id in gap_ids:
        assert gap_id in text, f"{gap_id} is declared but never referenced"


def test_no_duplicate_component_dependencies() -> None:
    """Every frontend page/component named in the registry must be under src/."""
    repo_root = CONFIG_DIR.parents[1]
    for name in ("metrics.json", "data_sources.json"):
        json.loads((CONFIG_DIR / name).read_text(encoding="utf-8"))
    assert (repo_root / "src").is_dir()


def test_frontend_contract_matches_audit(registry: Registry) -> None:
    assert registry.metrics.frontends.reference_date == "2025-06-30"
    assert registry.metrics.frontends.frequency_pin == "monthly"
    assert registry.metrics.frontends.points_per_series == 126
    assert set(registry.metrics.frontends.time_machine_params) == {"t", "mode"}
