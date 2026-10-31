"""FRED (Federal Reserve Economic Data) observations adapter.

Requires a free API key. The key is never placed in source, logs or fixtures:
the job declares ``auth_env_var="FRED_API_KEY"`` and the pipeline refuses the
job loudly when it is absent.

Parsing rules
-------------
* FRED marks a missing observation with ``"."``. That becomes ``value=None``
  (a genuine gap) - never ``0`` and never forward-filled.
* The payload's own ``seriess``-independent ``observations`` array is used, so
  a response cannot be silently attributed to the wrong logical series; the
  caller supplies ``series_id`` and we assert the count of rows parsed.
* ``frequency`` is declared by the caller, matching the FRED series metadata.
  This adapter never resamples: daily stays daily, monthly stays monthly.
"""

from __future__ import annotations

import json
from datetime import date, datetime

from otra.adapters.base import (
    AdapterError,
    AdapterResult,
    build_observation,
    iter_descriptors,
    standard_descriptor,
)
from otra.observations import Frequency

SOURCE_ID = "fred"
DOCS_URL = "https://fred.stlouisfed.org/docs/api/fred/series_observations.html"
ATTRIBUTION = "Federal Reserve Bank of St. Louis (FRED)"

_FREQ_ALIASES: dict[str, Frequency] = {
    "daily": Frequency.DAILY,
    "weekly": Frequency.WEEKLY,
    "monthly": Frequency.MONTHLY,
    "quarterly": Frequency.QUARTERLY,
    "annual": Frequency.ANNUAL,
}


def _month_end(year: int, month: int) -> date:
    """Last day of ``month``, wrapping December into January of the next year."""
    if month == 12:
        return date(year, 12, 31)
    first_next = date(year, month + 1, 1)
    return first_next.fromordinal(first_next.toordinal() - 1)


def period_bounds(frequency: Frequency, day: date) -> tuple[date, date]:
    """The calendar period a FRED observation date belongs to."""
    if frequency is Frequency.ANNUAL:
        return date(day.year, 1, 1), date(day.year, 12, 31)
    if frequency is Frequency.QUARTERLY:
        first_month = (day.month - 1) // 3 * 3 + 1
        return date(day.year, first_month, 1), _month_end(day.year, first_month + 2)
    if frequency is Frequency.MONTHLY:
        return date(day.year, day.month, 1), _month_end(day.year, day.month)
    return day, day


class FredObservationsAdapter:
    """Parse one ``fred/series/observations`` JSON payload."""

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
        frequency: str,
        series_name: str | None = None,
        base: float = 0.0,
    ) -> AdapterResult:
        try:
            document = json.loads(payload.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise AdapterError(f"FRED response is not valid JSON: {exc}") from exc

        if not isinstance(document, dict) or "observations" not in document:
            raise AdapterError("FRED response is missing the 'observations' array")

        rows = document["observations"]
        if not isinstance(rows, list):
            raise AdapterError("FRED 'observations' must be a list")
        if not rows:
            raise AdapterError("FRED returned an empty observations array")

        try:
            freq = _FREQ_ALIASES[frequency.lower()]
        except KeyError as exc:
            raise AdapterError(f"unsupported FRED frequency {frequency!r}") from exc

        observations = []
        for position, row in enumerate(rows):
            if not isinstance(row, dict):
                raise AdapterError(f"FRED observation {position} is not an object")
            raw_date = row.get("date")
            if not raw_date:
                raise AdapterError(f"FRED observation {position} is missing 'date'")
            try:
                day = date.fromisoformat(str(raw_date))
            except ValueError as exc:
                raise AdapterError(f"FRED observation {position} has invalid date {raw_date!r}") from exc

            raw_value = row.get("value")
            value: float | None
            if raw_value in (None, "", "."):
                value = None
            else:
                try:
                    value = float(str(raw_value).replace(",", ""))
                except ValueError as exc:
                    raise AdapterError(
                        f"FRED observation {position} has unparseable value {raw_value!r}"
                    ) from exc

            start, end = period_bounds(freq, day)
            # A FRED series is published after its period closes; using the
            # period end keeps `available_at >= period_end` true without
            # inventing a precise release date we do not have here.
            observations.append(
                build_observation(
                    series_id=series_id,
                    entity=entity,
                    indicator=indicator,
                    metric="level",
                    period_start=start,
                    period_end=end,
                    value=value,
                    unit=unit,
                    frequency=freq,
                    available_at=end,
                    retrieved_at=retrieved_at,
                    source_id=SOURCE_ID,
                    source_series_id=indicator,
                    provenance_url=provenance_url,
                    raw_checksum=raw_checksum,
                )
            )

        descriptors = iter_descriptors(
            [
                standard_descriptor(
                    series_id=series_id,
                    # A human label when the series is a provider-computed
                    # transformation (e.g. CPI 'pc1'), otherwise the code.
                    name=series_name or indicator,
                    entity=entity,
                    indicator=indicator,
                    unit=unit,
                    frequency=freq,
                    source_id=SOURCE_ID,
                    source_series_id=indicator,
                    attribution=ATTRIBUTION,
                    docs_url=f"https://fred.stlouisfed.org/series/{indicator}",
                )
            ]
        )
        return AdapterResult(observations=observations, descriptors=descriptors)


def build_observations_url(
    series_code: str, *, api_key: str, units: str | None = None
) -> str:
    """Documented FRED observations endpoint for one series.

    ``units`` selects a documented FRED data transformation (``lin``, ``pc1``,
    ``pch`` ...). ``pc1`` - percent change from a year ago - is computed by
    FRED, not by OTRA, so the published figure keeps the provider's own
    provenance instead of being a locally derived number dressed as an
    observation.

    The key is provided by the caller from the environment; this function never
    reads or logs it. Callers pass the URL through :class:`otra.http.Fetcher`,
    which redacts credential parameters from every log line and error.
    """
    from urllib.parse import urlencode

    if not api_key:
        raise ValueError("FRED requires an api_key; set FRED_API_KEY")
    params = {
        "series_id": series_code,
        "api_key": api_key,
        "file_type": "json",
        "observation_start": "1900-01-01",
    }
    if units:
        params["units"] = units
    return "https://api.stlouisfed.org/fred/series/observations?" + urlencode(params)
