"""Eurostat dissemination API adapter (JSON-stat 2.0).

Eurostat returns a **JSON-stat 2.0** dataset: dimensions declare an ordering
and sizes, and ``value`` is a sparse map from a flat row-major index to a value.
This adapter decodes that index properly rather than assuming the common case
that only the time dimension varies.

Guarantees
----------
* A flat index with no entry in ``value`` is a genuine gap and is stored as
  ``None``, never ``0`` and never interpolated.
* The requested ``geo``/``coicop``/``unit`` are asserted against the response,
  so a value can never be attributed to the wrong entity or measure.
* A dimension ordering other than the declared one is handled from ``id`` and
  ``size``, not from a hardcoded assumption.
"""

from __future__ import annotations

import json
from datetime import date, datetime
from itertools import product
from typing import Any

from otra.adapters.base import (
    AdapterError,
    AdapterResult,
    build_observation,
    iter_descriptors,
    month_bounds,
    standard_descriptor,
)
from otra.observations import Frequency

SOURCE_ID = "eurostat"
DOCS_URL = "https://ec.europa.eu/eurostat/web/api-introduction"
ATTRIBUTION = "Eurostat"


def _category_codes(dimension: dict[str, Any]) -> list[str]:
    """Category codes ordered by their declared index position."""
    category = dimension.get("category") or {}
    index = category.get("index")
    if isinstance(index, dict):
        return [code for code, _ in sorted(index.items(), key=lambda kv: kv[1])]
    if isinstance(index, list):
        return list(index)
    raise AdapterError("dimension is missing a usable category index")


def _parse_time_code(code: str) -> tuple[date, date, Frequency]:
    """Expand a Eurostat time code into a period.

    Supports ``YYYY`` (annual), ``YYYY-Qn`` (quarterly) and ``YYYY-MM``
    (monthly). Anything else raises rather than guessing.
    """
    text = code.strip()
    try:
        if len(text) == 4 and text.isdigit():
            year = int(text)
            return date(year, 1, 1), date(year, 12, 31), Frequency.ANNUAL
        if "-Q" in text:
            year_part, quarter_part = text.split("-Q", 1)
            year = int(year_part)
            quarter = int(quarter_part)
            if not 1 <= quarter <= 4:
                raise AdapterError(f"quarter out of range: {text!r}")
            start_month = (quarter - 1) * 3 + 1
            start, _ = month_bounds(year, start_month)
            _, end = month_bounds(year, start_month + 2)
            return start, end, Frequency.QUARTERLY
        if len(text) == 7 and text[4] == "-":
            year = int(text[:4])
            month = int(text[5:7])
            start, end = month_bounds(year, month)
            return start, end, Frequency.MONTHLY
    except ValueError as exc:
        raise AdapterError(f"unparseable time code {code!r}") from exc
    raise AdapterError(f"unsupported time code format: {code!r}")


class EurostatJsonStatAdapter:
    """Parse one Eurostat JSON-stat 2.0 dataset."""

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
        expected_geo: str,
        expected_coicop: str,
        expected_unit: str | None = None,
    ) -> AdapterResult:
        try:
            document = json.loads(payload.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise AdapterError(f"Eurostat response is not valid JSON: {exc}") from exc

        if not isinstance(document, dict):
            raise AdapterError("Eurostat response must be a JSON object")

        dimension_ids = document.get("id")
        sizes = document.get("size")
        values = document.get("value")
        dimensions = document.get("dimension")

        if not isinstance(dimension_ids, list) or not dimension_ids:
            raise AdapterError("Eurostat dataset is missing 'id'")
        if not isinstance(sizes, list) or len(sizes) != len(dimension_ids):
            raise AdapterError(
                "Eurostat 'size' must be a list matching 'id' in length"
            )
        if not isinstance(values, dict):
            raise AdapterError("Eurostat 'value' must be an object")
        if not isinstance(dimensions, dict):
            raise AdapterError("Eurostat 'dimension' must be an object")

        # Validate structure before content, so an ill-formed dataset reports a
        # structural error rather than a misleading content mismatch.
        if "time" not in dimension_ids:
            raise AdapterError("Eurostat dataset has no 'time' dimension")

        # Assert the response actually describes what was requested.
        geo_codes = _category_codes(dimensions.get("geo", {}))
        coicop_codes = _category_codes(dimensions.get("coicop", {}))
        if geo_codes != [expected_geo]:
            raise AdapterError(
                f"response geo {geo_codes} does not match requested {expected_geo!r}"
            )
        if coicop_codes != [expected_coicop]:
            raise AdapterError(
                f"response coicop {coicop_codes} does not match requested {expected_coicop!r}"
            )
        if expected_unit is not None:
            unit_codes = _category_codes(dimensions.get("unit", {}))
            if unit_codes != [expected_unit]:
                raise AdapterError(
                    f"response unit {unit_codes} does not match requested {expected_unit!r}"
                )

        # Build the ordered code list per dimension, in declared order.
        ordered_codes = [
            _category_codes(dimensions[dim_id]) for dim_id in dimension_ids
        ]

        time_position = dimension_ids.index("time")
        time_codes = ordered_codes[time_position]

        # Strides for row-major flattening of a coordinate tuple.
        strides = [1] * len(sizes)
        for i in range(len(sizes) - 2, -1, -1):
            strides[i] = strides[i + 1] * sizes[i + 1]

        observations = []
        gaps = 0

        for coordinate in product(*[range(size) for size in sizes]):
            flat = sum(c * s for c, s in zip(coordinate, strides))

            raw_value = values.get(str(flat))
            if raw_value is None:
                value = None
                gaps += 1
            else:
                value = float(raw_value)

            time_code = time_codes[coordinate[time_position]]
            period_start, period_end, frequency = _parse_time_code(time_code)

            observations.append(
                build_observation(
                    series_id=series_id,
                    entity=entity,
                    indicator=indicator,
                    metric="level",
                    period_start=period_start,
                    period_end=period_end,
                    value=value,
                    unit=unit,
                    frequency=frequency,
                    available_at=period_end,
                    retrieved_at=retrieved_at,
                    source_id=SOURCE_ID,
                    source_series_id=document.get("extension", {}).get("id"),
                    provenance_url=provenance_url,
                    raw_checksum=raw_checksum,
                )
            )

        if not observations:
            raise AdapterError("Eurostat dataset contained no observations")

        observations.sort(key=lambda o: o.period_end)

        descriptors = [
            standard_descriptor(
                series_id=series_id,
                name=indicator,
                entity=entity,
                indicator=indicator,
                unit=unit,
                frequency=observations[0].frequency,
                source_id=SOURCE_ID,
                source_series_id=document.get("extension", {}).get("id") or "",
                attribution=ATTRIBUTION,
                docs_url=DOCS_URL,
            )
        ]

        return AdapterResult(
            observations=observations,
            descriptors=iter_descriptors(descriptors),
            gaps=gaps,
        )


def build_hicp_url(
    geo: str,
    coicop: str = "CP00",
    unit: str = "RCH_A",
    last_time_periods: int = 360,
) -> str:
    """Canonical Eurostat HICP annual-rate-of-change URL.

    ``last_time_periods=360`` asks for the newest 360 monthly periods - thirty
    years of history, since the dataset starts in 1997-01. This is a *depth*
    choice only: Eurostat returns whatever its dissemination actually holds, so
    a provider that has not published the current month simply ends earlier and
    OTRA stores that honestly instead of back-filling it.
    """
    from urllib.parse import urlencode

    base = "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/prc_hicp_manr"
    return f"{base}?{urlencode({'geo': geo, 'coicop': coicop, 'unit': unit, 'lastTimePeriod': last_time_periods, 'format': 'JSON'})}"
