"""BLS Public Data API v2 adapter.

Parses the ``timeseries/data`` response into monthly observations. BLS reports
monthly series with ``period`` codes like ``M01``..``M12``; the special code
``M13`` is an **annual average**, which this adapter stores separately rather
than misreading as a month.

Guarantees
----------
* A ``value`` of ``"-"`` (BLS's marker for an unavailable observation) is stored
  as ``None``, never ``0``. Real example: October 2025 was unavailable due to
  the 2025 lapse in appropriations.
* Annual-average rows (``M13``) are emitted on a distinct series id so they can
  never be confused with a monthly reading.
* A response whose ``status`` is not ``REQUEST_SUCCEEDED`` raises; it is never
  treated as an empty-but-valid dataset.
"""

from __future__ import annotations

import json
from datetime import date, datetime

from otra.adapters.base import (
    AdapterError,
    AdapterResult,
    build_observation,
    iter_descriptors,
    month_bounds,
    parse_optional_float,
    standard_descriptor,
)
from otra.observations import Frequency

SOURCE_ID = "bls"
DOCS_URL = "https://www.bls.gov/developers/"
ATTRIBUTION = "U.S. Bureau of Labor Statistics"

# BLS period code -> (is_annual_average, month or None)
_ANNUAL_AVERAGE_PERIOD = "M13"


class BlsApiAdapter:
    """Parse one BLS v2 timeseries response (one or more series)."""

    source_id = SOURCE_ID

    def parse(
        self,
        payload: bytes,
        *,
        retrieved_at: datetime,
        raw_checksum: str,
        provenance_url: str,
        entity: str,
        series_id: str,
        indicator: str,
        unit: str,
        include_annual_average: bool = False,
    ) -> AdapterResult:
        try:
            document = json.loads(payload.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise AdapterError(f"BLS response is not valid JSON: {exc}") from exc

        if not isinstance(document, dict):
            raise AdapterError("BLS response must be a JSON object")

        status = document.get("status")
        if status != "REQUEST_SUCCEEDED":
            message = document.get("message")
            raise AdapterError(
                f"BLS request did not succeed (status={status!r}, message={message!r})"
            )

        results = document.get("Results") or {}
        series_list = results.get("series")
        if not isinstance(series_list, list) or not series_list:
            raise AdapterError("BLS response contains no series")

        if len(series_list) > 1:
            raise AdapterError(
                f"BLS response contains {len(series_list)} series; fetch one at a time"
            )

        series_block = series_list[0]
        if not isinstance(series_block, dict):
            raise AdapterError("BLS series block must be an object")

        reported_id = series_block.get("seriesID")
        if not reported_id:
            raise AdapterError("BLS series block is missing seriesID")

        data = series_block.get("data")
        if not isinstance(data, list):
            raise AdapterError("BLS series data must be a list")

        observations = []

        for position, row in enumerate(data):
            if not isinstance(row, dict):
                raise AdapterError(f"BLS row {position} is not an object")

            raw_period = str(row.get("period", "")).strip()
            if not raw_period.startswith("M"):
                raise AdapterError(
                    f"BLS row {position} has unrecognised period {raw_period!r}"
                )

            is_annual_average = raw_period == _ANNUAL_AVERAGE_PERIOD
            if is_annual_average and not include_annual_average:
                continue  # skip annual averages by default; they are not monthly

            try:
                year = int(str(row.get("year", "")).strip())
            except ValueError as exc:
                raise AdapterError(
                    f"BLS row {position} has unparseable year {row.get('year')!r}"
                ) from exc

            if is_annual_average:
                period_start, period_end = date(year, 1, 1), date(year, 12, 31)
                frequency = Frequency.ANNUAL
                target_series = f"{series_id}.annual"
                metric = "annual_average"
            else:
                month = int(raw_period[1:])
                if not 1 <= month <= 12:
                    raise AdapterError(
                        f"BLS row {position} has month out of range: {raw_period!r}"
                    )
                period_start, period_end = month_bounds(year, month)
                frequency = Frequency.MONTHLY
                target_series = series_id
                metric = "level"

            value = parse_optional_float(row.get("value"))

            observations.append(
                build_observation(
                    series_id=target_series,
                    entity=entity,
                    indicator=indicator,
                    metric=metric,
                    period_start=period_start,
                    period_end=period_end,
                    value=value,
                    unit=unit,
                    frequency=frequency,
                    # Monthly labour data are published the following month; the
                    # adapter does not attempt to model the exact release lag.
                    available_at=period_end,
                    retrieved_at=retrieved_at,
                    source_id=SOURCE_ID,
                    source_series_id=reported_id,
                    provenance_url=provenance_url,
                    raw_checksum=raw_checksum,
                )
            )

        if not observations:
            raise AdapterError("BLS series contained no usable observations")

        descriptors = [
            standard_descriptor(
                series_id=series_id,
                name=indicator,
                entity=entity,
                indicator=indicator,
                unit=unit,
                frequency=Frequency.MONTHLY,
                source_id=SOURCE_ID,
                source_series_id=reported_id,
                attribution=ATTRIBUTION,
                docs_url=f"https://data.bls.gov/timeseries/{reported_id}",
            )
        ]
        if any(o.series_id.endswith(".annual") for o in observations):
            descriptors.append(
                standard_descriptor(
                    series_id=f"{series_id}.annual",
                    name=f"{indicator} (annual average)",
                    entity=entity,
                    indicator=indicator,
                    unit=unit,
                    frequency=Frequency.ANNUAL,
                    source_id=SOURCE_ID,
                    source_series_id=reported_id,
                    attribution=ATTRIBUTION,
                    docs_url=f"https://data.bls.gov/timeseries/{reported_id}",
                )
            )

        return AdapterResult(
            observations=observations,
            descriptors=iter_descriptors(descriptors),
        )


def build_request_url(series_id: str, start_year: int, end_year: int) -> str:
    """Canonical BLS v2 GET request URL for one series."""
    from urllib.parse import urlencode

    base = f"https://api.bls.gov/publicAPI/v2/timeseries/data/{series_id}"
    return f"{base}?{urlencode({'startyear': start_year, 'endyear': end_year})}"
