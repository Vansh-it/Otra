"""US Treasury daily par yield-curve adapter.

Parses the ``daily-treasury-rates`` CSV into one series per published maturity.
The 10-year column is emitted as ``mkt.us10y`` to match the metric registry;
the remaining tenors are emitted as ``yc.us.<tenor>`` for the Yield Curve Lab.

Guarantees
----------
* A maturity the provider leaves blank (or marks ``N/A``) is stored as
  ``value=None`` - a genuine gap - never ``0`` and never interpolated.
* Only columns present in the CSV header are parsed. A maturity that is not in
  the header yields no series at all, rather than a fabricated flat series.
"""

from __future__ import annotations

import csv
import io
from datetime import date, datetime

from otra.adapters.base import (
    AdapterError,
    AdapterResult,
    build_observation,
    iter_descriptors,
    parse_optional_float,
    standard_descriptor,
)
from otra.observations import Frequency

SOURCE_ID = "us_treasury"
DOCS_URL = (
    "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/"
    "TextView?type=daily_treasury_yield_curve"
)
ATTRIBUTION = "U.S. Department of the Treasury"

# CSV column label -> tenor key. The 10-year is special-cased to the market id
# the frontend already depends on (see backend/config/metrics.json).
TENOR_COLUMNS: dict[str, str] = {
    "1 Mo": "1m",
    "1.5 Month": "1_5m",
    "2 Mo": "2m",
    "3 Mo": "3m",
    "4 Mo": "4m",
    "6 Mo": "6m",
    "1 Yr": "1y",
    "2 Yr": "2y",
    "3 Yr": "3y",
    "5 Yr": "5y",
    "7 Yr": "7y",
    "10 Yr": "10y",
    "20 Yr": "20y",
    "30 Yr": "30y",
}

TENOR_LABELS: dict[str, str] = {
    "1m": "1-month",
    "1_5m": "1.5-month",
    "2m": "2-month",
    "3m": "3-month",
    "4m": "4-month",
    "6m": "6-month",
    "1y": "1-year",
    "2y": "2-year",
    "3y": "3-year",
    "5y": "5-year",
    "7y": "7-year",
    "10y": "10-year",
    "20y": "20-year",
    "30y": "30-year",
}

# Tenor -> additional frontend market series id. The 10-year is published as
# BOTH its market id (consumed by the market dossier) and its curve id (consumed
# by the Yield Curve Lab / derived curve), so the curve always has a long end.
MARKET_SERIES_IDS: dict[str, str] = {"10y": "mkt.us10y"}


def series_id_for(tenor: str) -> str:
    return MARKET_SERIES_IDS.get(tenor, f"yc.us.{tenor}")


def parse_date(raw: str) -> date:
    """Treasury publishes dates as MM/DD/YYYY."""
    text = raw.strip()
    for fmt in ("%m/%d/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise AdapterError(f"unparseable date: {raw!r}")


class TreasuryYieldCurveAdapter:
    """Parse the Treasury daily yield-curve CSV."""

    source_id = SOURCE_ID

    def parse(
        self,
        payload: bytes,
        *,
        retrieved_at: datetime,
        raw_checksum: str,
        provenance_url: str,
    ) -> AdapterResult:
        text = payload.decode("utf-8", "replace")
        reader = csv.reader(io.StringIO(text))
        try:
            header = next(reader)
        except StopIteration as exc:
            raise AdapterError("Treasury CSV is empty") from exc

        header = [col.strip() for col in header]
        if not header or header[0].lower() != "date":
            raise AdapterError(
                f"Treasury CSV first column must be 'Date', got {header[:1]!r}"
            )

        # Only parse tenors actually present in this payload.
        present: list[tuple[int, str]] = []
        for index, column in enumerate(header):
            tenor = TENOR_COLUMNS.get(column)
            if tenor is not None:
                present.append((index, tenor))

        if not present:
            raise AdapterError("Treasury CSV contains no recognised maturity columns")

        observations = []
        rows_parsed = 0

        for row_number, row in enumerate(reader, start=2):
            if not row or not row[0].strip():
                continue  # trailing blank line
            if len(row) <= max(i for i, _ in present):
                raise AdapterError(
                    f"row {row_number} has {len(row)} fields, expected at least "
                    f"{max(i for i, _ in present) + 1}"
                )

            day = parse_date(row[0])
            rows_parsed += 1

            for index, tenor in present:
                raw_value = row[index]
                try:
                    value = parse_optional_float(raw_value)
                except AdapterError as exc:
                    raise AdapterError(f"row {row_number}, tenor {tenor}: {exc}") from exc

                for emitted_id in _series_ids_for(tenor):
                    observations.append(
                        build_observation(
                            series_id=emitted_id,
                            entity="US",
                            indicator="treasury_yield",
                            metric="level",
                            period_start=day,
                            period_end=day,
                            value=value,
                            unit="%",
                            frequency=Frequency.DAILY,
                            # Published the same day the rate applies to.
                            available_at=day,
                            retrieved_at=retrieved_at,
                            source_id=SOURCE_ID,
                            source_series_id=_column_for(tenor),
                            provenance_url=provenance_url,
                            raw_checksum=raw_checksum,
                        )
                    )

        if rows_parsed == 0:
            raise AdapterError("Treasury CSV contained a header but no data rows")

        descriptors = [
            standard_descriptor(
                series_id=emitted_id,
                name=f"US Treasury {TENOR_LABELS[tenor]} par yield",
                entity="US",
                indicator="treasury_yield",
                unit="%",
                frequency=Frequency.DAILY,
                source_id=SOURCE_ID,
                source_series_id=_column_for(tenor),
                attribution=ATTRIBUTION,
                docs_url=DOCS_URL,
            )
            for _, tenor in present
            for emitted_id in _series_ids_for(tenor)
        ]

        return AdapterResult(
            observations=observations,
            descriptors=iter_descriptors(descriptors),
        )


def _series_ids_for(tenor: str) -> list[str]:
    """Every canonical series id a tenor feeds.

    The 10-year feeds both the market dossier and the curve; other tenors feed
    the curve only.
    """
    ids = [f"yc.us.{tenor}"]
    market = MARKET_SERIES_IDS.get(tenor)
    if market and market not in ids:
        ids.insert(0, market)
    return ids


def _column_for(tenor: str) -> str:
    """Reverse lookup: tenor key back to the provider's column label."""
    for label, key in TENOR_COLUMNS.items():
        if key == tenor:
            return label
    raise KeyError(tenor)
