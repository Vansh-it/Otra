"""Canonical observation schema.

OTRA separates six data layers. They are never conflated:

1. **Raw captures**   - immutable bytes exactly as returned by a provider,
                        with checksum, headers and retrieval time.
2. **Observations**   - the normalized records in this module: one measured
                        value for one series over one period.
3. **Derived metrics** - computed from observations by a documented formula.
4. **Curated events**  - hand-researched historical facts with citations.
5. **Editorial**       - authored interpretation, never presented as measured.
6. **Illustrative**    - fixtures used only to exercise the UI.

Invariants enforced here (and tested in ``test_observations.py``):

* A missing measurement is ``value=None``. It is **never** coerced to ``0``,
  and it is never interpolated or forward-filled.
* Every observation carries provenance (source id, series id, retrieval time,
  raw checksum, evidence URL) unless it is explicitly marked illustrative.
* An illustrative observation may never be stored in the same series as a
  sourced one.
* ``available_at`` (when the public could first see the value) is never before
  the observation's own period end.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from enum import Enum
from typing import Any, Iterable

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

SCHEMA_VERSION = 1


class Frequency(str, Enum):
    DAILY = "daily"
    WEEKLY = "weekly"
    MONTHLY = "monthly"
    QUARTERLY = "quarterly"
    ANNUAL = "annual"
    EVENT = "event"


class ObservationStatus(str, Enum):
    """How much the value can be trusted, and whether it is real at all."""

    FINAL = "final"  # sourced, past its revision window
    PROVISIONAL = "provisional"  # sourced, still subject to revision
    ILLUSTRATIVE = "illustrative"  # synthetic; must never be shown as measured


class ValidationStatus(str, Enum):
    VALIDATED = "validated"
    PENDING = "pending"
    FAILED = "failed"


class Observation(BaseModel):
    """One measured (or explicitly illustrative) value for one series and period."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    series_id: str = Field(min_length=1, max_length=120)
    entity: str = Field(min_length=1, max_length=80)
    indicator: str = Field(min_length=1, max_length=80)
    metric: str = Field(default="level", min_length=1, max_length=80)

    period_start: date
    period_end: date
    value: float | None = None

    unit: str = Field(min_length=1, max_length=40)
    frequency: Frequency
    status: ObservationStatus
    validation: ValidationStatus = ValidationStatus.PENDING

    available_at: date
    retrieved_at: datetime
    source_id: str | None = None
    source_series_id: str | None = None
    provenance_url: str | None = None
    raw_checksum: str | None = None
    revision: int = Field(default=0, ge=0)
    notes: str | None = None

    # -- validators -----------------------------------------------------

    @field_validator("retrieved_at")
    @classmethod
    def _retrieved_at_is_tz_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("retrieved_at must be timezone-aware")
        return value

    @field_validator("raw_checksum")
    @classmethod
    def _checksum_is_sha256_hex(cls, value: str | None) -> str | None:
        if value is None:
            return value
        if len(value) != 64 or any(c not in "0123456789abcdef" for c in value):
            raise ValueError("raw_checksum must be a 64-character lowercase hex sha256")
        return value

    @field_validator("unit")
    @classmethod
    def _unit_is_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("unit must not be blank")
        return value.strip()

    @model_validator(mode="after")
    def _period_and_provenance_are_sound(self) -> Observation:
        if self.period_end < self.period_start:
            raise ValueError(
                f"period_end {self.period_end} is before period_start {self.period_start}"
            )
        # A value cannot become publicly available before its own period exists.
        if self.available_at < self.period_end:
            raise ValueError(
                f"available_at {self.available_at} precedes period_end {self.period_end}"
            )
        if self.status is ObservationStatus.ILLUSTRATIVE:
            # Illustrative records must be self-describing so they can never be
            # mistaken for, or merged into, sourced data.
            if not self.notes:
                raise ValueError("illustrative observations require a disclosure note")
            return self

        missing = [
            name
            for name, val in (
                ("source_id", self.source_id),
                ("source_series_id", self.source_series_id),
                ("provenance_url", self.provenance_url),
                ("raw_checksum", self.raw_checksum),
            )
            if not val
        ]
        if missing:
            raise ValueError(
                "sourced observations require provenance; missing: " + ", ".join(missing)
            )
        return self

    # -- derived helpers ------------------------------------------------

    @property
    def is_missing(self) -> bool:
        """True when the provider reported no value. Never treat as zero."""
        return self.value is None

    @property
    def is_sourced(self) -> bool:
        return self.status is not ObservationStatus.ILLUSTRATIVE

    @property
    def period_label(self) -> str:
        """Human/period key matching the frequency granularity."""
        if self.frequency is Frequency.ANNUAL:
            return f"{self.period_end.year}"
        if self.frequency is Frequency.QUARTERLY:
            quarter = (self.period_end.month - 1) // 3 + 1
            return f"{self.period_end.year}-Q{quarter}"
        if self.frequency in {Frequency.MONTHLY, Frequency.WEEKLY}:
            return f"{self.period_end.year}-{self.period_end.month:02d}"
        return self.period_end.isoformat()


class SeriesDescriptor(BaseModel):
    """Metadata describing a series; one series has many observations."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    series_id: str = Field(min_length=1, max_length=120)
    name: str = Field(min_length=1, max_length=200)
    entity: str
    indicator: str
    unit: str
    frequency: Frequency
    source_id: str | None = None
    source_series_id: str | None = None
    attribution: str | None = None
    docs_url: str | None = None

    @model_validator(mode="after")
    def _sourced_series_declare_source(self) -> SeriesDescriptor:
        if self.source_id and not self.source_series_id:
            raise ValueError(f"series {self.series_id}: source_id without source_series_id")
        return self


def validate_collection(
    observations: Iterable[Observation],
    *,
    allow_mixed_status: bool = False,
) -> list[Observation]:
    """Validate a batch against the cross-record invariants.

    * A series must not mix illustrative and sourced observations.
    * A series must not contain duplicate periods.
    * A series must have a single, consistent unit and frequency.
    """
    records = list(observations)
    by_series: dict[str, list[Observation]] = {}
    for record in records:
        by_series.setdefault(record.series_id, []).append(record)

    for series_id, items in by_series.items():
        units = {i.unit for i in items}
        if len(units) > 1:
            raise ValueError(f"series {series_id} mixes units: {sorted(units)}")
        freqs = {i.frequency for i in items}
        if len(freqs) > 1:
            raise ValueError(f"series {series_id} mixes frequencies: {sorted(freqs)}")

        statuses = {i.status for i in items}
        if not allow_mixed_status and ObservationStatus.ILLUSTRATIVE in statuses:
            if len(statuses) > 1:
                raise ValueError(
                    f"series {series_id} mixes illustrative and sourced observations"
                )

        seen: set[tuple[date, date]] = set()
        for item in items:
            key = (item.period_start, item.period_end)
            if key in seen:
                raise ValueError(
                    f"series {series_id} has a duplicate period {item.period_start}..{item.period_end}"
                )
            seen.add(key)

    return records


def summarise(records: Iterable[Observation]) -> dict[str, Any]:
    """Compact, provenance-safe summary for logs and manifests (no raw values)."""
    items = list(records)
    series = {r.series_id for r in items}
    return {
        "schema_version": SCHEMA_VERSION,
        "observations": len(items),
        "series": len(series),
        "missing_values": sum(1 for r in items if r.is_missing),
        "illustrative": sum(1 for r in items if r.status is ObservationStatus.ILLUSTRATIVE),
        "sourced": sum(1 for r in items if r.is_sourced),
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


def assert_same_schema_version(payload: dict[str, Any]) -> None:
    """Refuse to consume a payload written by an incompatible schema version."""
    version = payload.get("schema_version")
    if version != SCHEMA_VERSION:
        raise ValueError(
            f"payload schema_version {version!r} does not match {SCHEMA_VERSION}; "
            "run a migration before reading"
        )
