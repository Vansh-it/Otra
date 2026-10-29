"""Registry models and loader.

The registry is the machine-readable companion to
``BACKEND_01_DATA_SOURCE_BLUEPRINT.md``. It maps every frontend data dependency
to a source, a calculation, a curated definition, or a documented gap.

JSON (rather than YAML) is used deliberately: both the Python backend and the
Node/Svelte frontend test-suite read it with zero extra dependencies, which
lets ``tests/registry.test.ts`` validate that the registry actually covers the
real frontend data.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

EvidenceTier = Literal["V", "G", "P", "U", "W"]
Classification = Literal["S", "D", "C", "E", "I", "U"]
Priority = Literal["P0", "P1", "P2", "P3"]

_ALLOWED_TIERS = ("V", "G", "P", "U", "W")
_ALLOWED_CLASSES = ("S", "D", "C", "E", "I", "U")


class _Strict(BaseModel):
    """Reject unknown keys so a typo in a registry file fails fast."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class AuthSpec(_Strict):
    required: bool
    env_var: str | None = None
    note: str | None = None
    key_url: str | None = None
    free_tier: bool | None = None


class TransportSpec(_Strict):
    scheme: Literal["https"]
    verify_tls: bool = True
    max_bytes: int = 10_000_000
    ca_bundle: str | None = None

    @model_validator(mode="after")
    def _tls_is_not_optional(self) -> TransportSpec:
        if not self.verify_tls:  # pragma: no cover - guarded by Literal above
            raise ValueError("TLS verification may not be disabled")
        if self.scheme != "https":  # pragma: no cover - guarded by Literal above
            raise ValueError("Only HTTPS transports are permitted")
        return self


class Source(_Strict):
    id: str
    name: str
    publisher: str
    docs_url: str
    endpoint: str
    method: Literal["GET"]
    auth: AuthSpec
    rate_limits: str
    cadence: str
    typical_lag: str
    frequencies: list[str]
    coverage: str
    license: str
    attribution: str
    redistribution: str
    transport: TransportSpec
    tier: EvidenceTier
    status: str
    verified_at: str | None = None
    verification_evidence: str | None = None
    notes: str | None = None

    @model_validator(mode="after")
    def _evidence_is_consistent(self) -> Source:
        """A source may not claim a stronger status than its evidence tier."""
        if self.status == "verified" and self.tier != "V":
            raise ValueError(
                f"source {self.id}: status 'verified' requires tier 'V', got {self.tier!r}"
            )
        if self.tier == "V" and self.status not in {"verified"}:
            raise ValueError(
                f"source {self.id}: tier 'V' implies status 'verified', got {self.status!r}"
            )
        if self.status == "auth_required" and self.tier not in {"G", "U"}:
            raise ValueError(
                f"source {self.id}: status 'auth_required' requires tier 'G' or 'U'"
            )
        if self.auth.required and not self.auth.env_var:
            raise ValueError(f"source {self.id}: auth required but no env_var declared")
        return self


class MarketMetric(_Strict):
    id: str
    name: str
    ticker: str
    asset_class: str
    entity: str
    unit: str
    pages: list[str]
    components: list[str]
    current_class: Classification
    target_class: Classification
    source: str | None = None
    source_series_id: str | None = None
    fallback_source: str | None = None
    fallback_series_id: str | None = None
    tier: EvidenceTier
    status: str
    reason: str
    formula: str | None = None
    priority: Priority


class MonthlySourceRef(_Strict):
    source: str
    series: str
    entity: str
    tier: EvidenceTier
    note: str | None = None


class EconomyDimension(_Strict):
    id: str
    name: str
    unit: str
    frequency: str
    target_class: Classification
    source: str | None = None
    source_series_id: str | None = None
    tier: EvidenceTier
    status: str
    priority: Priority
    notes: str | None = None
    formula: str | None = None
    monthly_sources: list[MonthlySourceRef] = Field(default_factory=list)

    @model_validator(mode="after")
    def _sourced_dims_carry_identifiers(self) -> EconomyDimension:
        if self.target_class in {"S", "D"} and self.source is None:
            raise ValueError(
                f"dimension {self.id}: target_class {self.target_class} requires a source"
            )
        return self


class Economy(_Strict):
    id: str
    name: str
    code: str
    wb_country: str
    ecb_currency: str | None = None


class Signal(_Strict):
    id: str
    name: str
    indicator: str
    economy: str
    threshold: float
    operator: Literal["above", "below"]
    unit: str
    current_class: Classification
    target_class: Classification
    inputs: list[str]
    status: str
    priority: Priority
    caveat: str


class Lab(_Strict):
    id: str
    name: str
    current_class: Classification
    target_class: Classification
    inputs: list[str]
    metrics: list[str]
    status: str
    priority: Priority
    notes: str | None = None


class HistoricalEvent(_Strict):
    id: str
    classification: Classification = Field(alias="class")
    frames_class: Classification
    priority: Priority


class DerivedMetric(_Strict):
    id: str
    formula: str
    unit: str
    min_obs: int | str
    missing: str
    frequency: str
    assumption: str | None = None
    limitation: str | None = None
    requires: str | None = None


class CuratedContent(_Strict):
    dependency: str
    classification: Classification = Field(alias="class")
    file: str
    plan: str


class Gap(_Strict):
    id: str
    summary: str
    affects: list[str]
    owner_decision: bool | None = None
    owner_action: str | None = None


class FrontendContract(_Strict):
    reference_date: str
    frequency_pin: str
    points_per_series: int
    time_machine_params: list[str]
    vintage_note: str | None = None


class MetricsRegistry(_Strict):
    schema_note: str | None = Field(default=None, alias="$schema_note")
    schema_version: int
    generated: str
    classification_values: list[str]
    tier_values: list[str]
    frontends: FrontendContract
    markets: list[MarketMetric]
    economy_dimensions: list[EconomyDimension]
    economies: list[Economy]
    signals: list[Signal]
    labs: list[Lab]
    historical_events: list[HistoricalEvent]
    derived_metrics: list[DerivedMetric]
    curated_content: list[CuratedContent]
    gaps: list[Gap]

    @model_validator(mode="after")
    def _registry_is_well_formed(self) -> MetricsRegistry:
        _check_unique("market", [m.id for m in self.markets])
        _check_unique("dimension", [d.id for d in self.economy_dimensions])
        _check_unique("economy", [e.id for e in self.economies])
        _check_unique("signal", [s.id for s in self.signals])
        _check_unique("lab", [l.id for l in self.labs])
        _check_unique("event", [e.id for e in self.historical_events])
        _check_unique("derived metric", [d.id for d in self.derived_metrics])
        _check_unique("gap", [g.id for g in self.gaps])

        if self.classification_values != list(_ALLOWED_CLASSES):
            raise ValueError("classification_values must equal the canonical class set")
        if self.tier_values != list(_ALLOWED_TIERS):
            raise ValueError("tier_values must equal the canonical tier set")

        known_economies = {e.id for e in self.economies}
        for signal in self.signals:
            if signal.economy not in known_economies:
                raise ValueError(
                    f"signal {signal.id}: unknown economy {signal.economy!r}"
                )
        return self


class SourcesRegistry(_Strict):
    schema_note: str | None = Field(default=None, alias="$schema_note")
    schema_version: int
    generated: str
    evidence_tiers: dict[str, str]
    sources: list[Source]

    @model_validator(mode="after")
    def _sources_are_well_formed(self) -> SourcesRegistry:
        _check_unique("source", [s.id for s in self.sources])
        if set(self.evidence_tiers) != set(_ALLOWED_TIERS):
            raise ValueError("evidence_tiers must document every tier")
        return self

    def by_id(self, source_id: str) -> Source | None:
        return next((s for s in self.sources if s.id == source_id), None)

    def ids(self) -> set[str]:
        return {s.id for s in self.sources}


def _check_unique(label: str, ids: list[str]) -> None:
    seen: set[str] = set()
    duplicates: set[str] = set()
    for item in ids:
        if item in seen:
            duplicates.add(item)
        seen.add(item)
    if duplicates:
        raise ValueError(f"duplicate {label} ids: {sorted(duplicates)}")


class Registry(_Strict):
    """Both registries loaded together, with cross-file validation."""

    metrics: MetricsRegistry
    sources: SourcesRegistry

    @model_validator(mode="after")
    def _cross_references_resolve(self) -> Registry:
        known_sources = self.sources.ids()

        for market in self.metrics.markets:
            if market.source is not None and market.source not in known_sources:
                raise ValueError(f"market {market.id}: unknown source {market.source!r}")
            if (
                market.fallback_source is not None
                and market.fallback_source not in known_sources
            ):
                raise ValueError(
                    f"market {market.id}: unknown fallback source {market.fallback_source!r}"
                )

        for dimension in self.metrics.economy_dimensions:
            if dimension.source is not None and dimension.source not in known_sources:
                raise ValueError(
                    f"dimension {dimension.id}: unknown source {dimension.source!r}"
                )
            for ref in dimension.monthly_sources:
                if ref.source not in known_sources:
                    raise ValueError(
                        f"dimension {dimension.id}: unknown monthly source {ref.source!r}"
                    )

        for market in self.metrics.markets:
            self._check_status_evidence(f"market {market.id}", market.status, market.tier)
        for dimension in self.metrics.economy_dimensions:
            self._check_status_evidence(
                f"dimension {dimension.id}", dimension.status, dimension.tier
            )
        return self

    @staticmethod
    def _check_status_evidence(label: str, status: str, tier: str) -> None:
        """A metric may not present itself as sourced without sourced evidence."""
        if status == "verified" and tier != "V":
            raise ValueError(f"{label}: status 'verified' requires tier 'V'")
        if tier == "U" and status not in {"unsupported"}:
            raise ValueError(f"{label}: tier 'U' requires status 'unsupported'")

    # -- convenience accessors -------------------------------------------------

    def dimension(self, dimension_id: str) -> EconomyDimension:
        for dimension in self.metrics.economy_dimensions:
            if dimension.id == dimension_id:
                return dimension
        raise KeyError(dimension_id)

    def market(self, market_id: str) -> MarketMetric:
        for market in self.metrics.markets:
            if market.id == market_id:
                return market
        raise KeyError(market_id)

    def gap(self, gap_id: str) -> Gap:
        for gap in self.metrics.gaps:
            if gap.id == gap_id:
                return gap
        raise KeyError(gap_id)

    def economy_series_matrix(self) -> dict[str, dict[str, EconomyDimension]]:
        """The full (economy x dimension) product the economies page depends on."""
        return {
            economy.id: {d.id: d for d in self.metrics.economy_dimensions}
            for economy in self.metrics.economies
        }


def default_config_dir() -> Path:
    """``backend/config`` - resolved relative to this installed package."""
    return Path(__file__).resolve().parents[2] / "config"


def load_registry(config_dir: Path | None = None) -> Registry:
    """Load and cross-validate both registry files."""
    import json

    directory = Path(config_dir) if config_dir else default_config_dir()
    metrics_path = directory / "metrics.json"
    sources_path = directory / "data_sources.json"

    for path in (metrics_path, sources_path):
        if not path.is_file():
            raise FileNotFoundError(f"registry file not found: {path}")

    metrics_raw: dict[str, Any] = json.loads(metrics_path.read_text(encoding="utf-8"))
    sources_raw: dict[str, Any] = json.loads(sources_path.read_text(encoding="utf-8"))

    return Registry(
        metrics=MetricsRegistry.model_validate(metrics_raw),
        sources=SourcesRegistry.model_validate(sources_raw),
    )
