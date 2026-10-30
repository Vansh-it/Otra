"""Adapter base contract.

An adapter turns a provider payload into canonical :class:`Observation` records.
It must never fabricate data:

* A value the provider omits (blank, ``N/A``, ``..``, ``null``) becomes
  ``value=None``. It is never coerced to ``0``, and never interpolated.
* An adapter never invents an identifier, endpoint or field. Everything it reads
  must exist in the payload it was given.
* Parsing failures raise; they do not silently drop or pad data.

Adapters are pure with respect to I/O: they receive bytes and return records.
Fetching and raw-capture storage live in the pipeline, so an adapter can be
tested against a fixture with no network.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Any, Iterable, Protocol, runtime_checkable

from otra.observations import (
    Frequency,
    Observation,
    ObservationStatus,
    SeriesDescriptor,
    ValidationStatus,
)

# Provider spellings that mean "no observation". Anything else is a real value.
MISSING_TOKENS = frozenset({"", "n/a", "na", "..", "-", "null", "none", "nan"})


class AdapterError(ValueError):
    """A payload could not be parsed into observations."""


def parse_optional_float(raw: Any) -> float | None:
    """Parse a provider value, preserving 'missing' as ``None`` (never ``0``)."""
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        # bool is an int subclass; treat it as data corruption, not a number.
        if isinstance(raw, bool):
            raise AdapterError(f"unexpected boolean value: {raw!r}")
        value = float(raw)
        return None if value != value else value  # NaN -> None
    text = str(raw).strip()
    if text.lower() in MISSING_TOKENS:
        return None
    try:
        return float(text.replace(",", ""))
    except ValueError as exc:
        raise AdapterError(f"unparseable numeric value: {raw!r}") from exc


@dataclass(frozen=True)
class AdapterResult:
    """Everything an adapter produced for one fetch."""

    observations: list[Observation] = field(default_factory=list)
    descriptors: list[SeriesDescriptor] = field(default_factory=list)
    #: Number of observations the provider reported as having no value. These are
    #: genuine gaps, stored as ``None``; the count exists so a pipeline can log
    #: that a series came back thinner than expected.
    gaps: int = 0

    def __post_init__(self) -> None:
        # Validate eagerly so a bad batch fails here, not at write time.
        from otra.observations import validate_collection

        validate_collection(self.observations)


@runtime_checkable
class Adapter(Protocol):
    """Contract every source adapter implements."""

    source_id: str

    def parse(
        self,
        payload: bytes,
        *,
        retrieved_at: datetime,
        raw_checksum: str,
        provenance_url: str,
    ) -> AdapterResult:
        """Parse provider bytes into canonical observations."""
        ...


def month_bounds(year: int, month: int) -> tuple[date, date]:
    """First and last day of a calendar month."""
    start = date(year, month, 1)
    if month == 12:
        end = date(year, 12, 31)
    else:
        end = date(year, month + 1, 1).fromordinal(
            date(year, month + 1, 1).toordinal() - 1
        )
    return start, end


def annual_bounds(year: int) -> tuple[date, date]:
    return date(year, 1, 1), date(year, 12, 31)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def standard_descriptor(
    *,
    series_id: str,
    name: str,
    entity: str,
    indicator: str,
    unit: str,
    frequency: Frequency,
    source_id: str,
    source_series_id: str,
    attribution: str | None = None,
    docs_url: str | None = None,
) -> SeriesDescriptor:
    return SeriesDescriptor(
        series_id=series_id,
        name=name,
        entity=entity,
        indicator=indicator,
        unit=unit,
        frequency=frequency,
        source_id=source_id,
        source_series_id=source_series_id,
        attribution=attribution,
        docs_url=docs_url,
    )


def build_observation(
    *,
    series_id: str,
    entity: str,
    indicator: str,
    metric: str,
    period_start: date,
    period_end: date,
    value: float | None,
    unit: str,
    frequency: Frequency,
    available_at: date,
    retrieved_at: datetime,
    source_id: str,
    source_series_id: str,
    provenance_url: str,
    raw_checksum: str,
    status: ObservationStatus = ObservationStatus.FINAL,
    validation: ValidationStatus = ValidationStatus.VALIDATED,
    notes: str | None = None,
) -> Observation:
    """Single construction point, so provenance is never accidentally omitted."""
    return Observation(
        series_id=series_id,
        entity=entity,
        indicator=indicator,
        metric=metric,
        period_start=period_start,
        period_end=period_end,
        value=value,
        unit=unit,
        frequency=frequency,
        status=status,
        validation=validation,
        available_at=available_at,
        retrieved_at=retrieved_at,
        source_id=source_id,
        source_series_id=source_series_id,
        provenance_url=provenance_url,
        raw_checksum=raw_checksum,
        notes=notes,
    )


def iter_descriptors(descriptors: Iterable[SeriesDescriptor]) -> list[SeriesDescriptor]:
    """De-duplicate descriptors by series_id, keeping the first occurrence."""
    seen: dict[str, SeriesDescriptor] = {}
    for descriptor in descriptors:
        seen.setdefault(descriptor.series_id, descriptor)
    return list(seen.values())
