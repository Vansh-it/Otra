"""World Bank Open Data adapter.

Parses the v2 indicator response into annual observations. World Bank reports at
**annual** frequency; this adapter never synthesises monthly points to fit the
frontend's monthly pin (see gap Q7 in the metric registry).

Guarantees
----------
* ``value: null`` (a genuinely unavailable observation) is stored as ``None``,
  never ``0``.
* The indicator code is taken from the payload itself, so an adapter can never
  attribute a value to the wrong indicator.
* An empty ``data`` array is a valid "no observations" result, not an error and
  not a reason to invent rows.
"""

from __future__ import annotations

import json
from datetime import date, datetime

from otra.adapters.base import (
    AdapterError,
    AdapterResult,
    annual_bounds,
    build_observation,
    iter_descriptors,
    parse_optional_float,
    standard_descriptor,
)
from otra.observations import Frequency

SOURCE_ID = "world_bank"
DOCS_URL = "https://datahelpdesk.worldbank.org/knowledgebase/articles/889392"
ATTRIBUTION = "World Bank Open Data"


class WorldBankAdapter:
    """Parse one World Bank indicator response (one country, one indicator)."""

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
        indicator_name: str,
        unit: str = "%",
    ) -> AdapterResult:
        try:
            document = json.loads(payload.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise AdapterError(f"World Bank response is not valid JSON: {exc}") from exc

        if not isinstance(document, list) or len(document) < 2:
            raise AdapterError(
                "World Bank response must be a [metadata, data] pair; "
                f"got {type(document).__name__} with length "
                f"{len(document) if isinstance(document, list) else 'n/a'}"
            )

        rows = document[1]
        if rows is None:
            rows = []
        if not isinstance(rows, list):
            raise AdapterError(f"World Bank data section must be a list, got {type(rows).__name__}")

        observations = []
        indicator_codes: set[str] = set()

        for position, row in enumerate(rows):
            if not isinstance(row, dict):
                raise AdapterError(f"row {position} is not an object")

            indicator_block = row.get("indicator") or {}
            code = indicator_block.get("id")
            if not code:
                raise AdapterError(f"row {position} is missing indicator.id")
            indicator_codes.add(code)

            raw_year = row.get("date")
            if not raw_year:
                raise AdapterError(f"row {position} is missing date")
            try:
                year = int(str(raw_year)[:4])
            except ValueError as exc:
                raise AdapterError(f"row {position} has unparseable year {raw_year!r}") from exc

            start, end = annual_bounds(year)
            value = parse_optional_float(row.get("value"))

            observations.append(
                build_observation(
                    series_id=series_id,
                    entity=entity,
                    indicator=indicator_name,
                    metric="level",
                    period_start=start,
                    period_end=end,
                    value=value,
                    unit=unit,
                    frequency=Frequency.ANNUAL,
                    # Annual data is not knowable until the year has ended; the
                    # adapter does not attempt to model a release lag.
                    available_at=date(year, 12, 31),
                    retrieved_at=retrieved_at,
                    source_id=SOURCE_ID,
                    source_series_id=code,
                    provenance_url=provenance_url,
                    raw_checksum=raw_checksum,
                )
            )

        if len(indicator_codes) > 1:
            raise AdapterError(
                f"response mixes indicators {sorted(indicator_codes)}; "
                "fetch one indicator per request"
            )

        code = next(iter(indicator_codes), None)
        descriptors = []
        if code:
            descriptors.append(
                standard_descriptor(
                    series_id=series_id,
                    name=indicator_name,
                    entity=entity,
                    indicator=indicator_name,
                    unit=unit,
                    frequency=Frequency.ANNUAL,
                    source_id=SOURCE_ID,
                    source_series_id=code,
                    attribution=ATTRIBUTION,
                    docs_url=f"https://data.worldbank.org/indicator/{code}",
                )
            )

        return AdapterResult(
            observations=observations,
            descriptors=iter_descriptors(descriptors),
        )


def build_request_url(country: str, indicator: str, per_page: int = 200) -> str:
    """Canonical World Bank request URL for one country/indicator pair.

    The full documented history from 1960 to the current year is requested in a
    single page. ``mrnev`` (most-recent non-empty value) is deliberately **not**
    used: it would collapse a 66-year indicator series to one point, which is
    how every World Bank series used to ship with a single observation. The
    World Bank returns newest-first; sorting is the store's job, never the
    adapter's. ``per_page=200`` covers the whole 1960-present range in one
    response (66 rows for these indicators), so no pagination is needed.
    """
    from urllib.parse import urlencode

    base = f"https://api.worldbank.org/v2/country/{country}/indicator/{indicator}"
    query = urlencode({"format": "json", "per_page": per_page, "date": f"1960:{date.today().year}"})
    return f"{base}?{query}"
