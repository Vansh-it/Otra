"""ECB Data Portal (SDMX) adapter.

Parses the ``format=csvdata`` representation of an ECB SDMX flow into
observations. Used for euro-area reference exchange rates (which drive the
economies page currency index) and, later, policy rates.

The CSV is column-oriented with named SDMX attributes, so the parser locates
columns by header name rather than by position - ECB adds and reorders
columns between flows.

Guarantees
----------
* An empty ``OBS_VALUE`` is stored as ``None``, never ``0``.
* ``TIME_PERIOD`` is parsed at the granularity implied by ``FREQ`` (``D`` ->
  day, ``M`` -> month, ``Q`` -> quarter, ``A`` -> year). A granularity the
  adapter does not understand raises rather than guessing.
* Rows whose ``OBS_VALUE`` is empty are still emitted, so a genuine gap in an
    otherwise-populated series is visible rather than silently dropped.
"""

from __future__ import annotations

import csv
import io
from datetime import date, datetime

from otra.adapters.base import (
    AdapterError,
    AdapterResult,
    annual_bounds,
    build_observation,
    iter_descriptors,
    month_bounds,
    parse_optional_float,
    standard_descriptor,
)
from otra.observations import Frequency

SOURCE_ID = "ecb"
DOCS_URL = "https://data.ecb.europa.eu/help/api/data"
ATTRIBUTION = "European Central Bank"

# SDMX FREQ code -> canonical frequency, plus how to expand TIME_PERIOD.
_FREQ_MAP: dict[str, Frequency] = {
    "D": Frequency.DAILY,
    "M": Frequency.MONTHLY,
    "Q": Frequency.QUARTERLY,
    "A": Frequency.ANNUAL,
}


def _parse_time_period(freq: str, raw: str) -> tuple[date, date]:
    """Expand an SDMX TIME_PERIOD into (period_start, period_end)."""
    text = raw.strip()
    try:
        if freq == "D":
            day = date.fromisoformat(text)
            return day, day
        if freq == "M":
            year, month = text.split("-")
            return month_bounds(int(year), int(month))
        if freq == "Q":
            year, quarter = text.split("-Q")
            start_month = (int(quarter) - 1) * 3 + 1
            start, _ = month_bounds(int(year), start_month)
            _, end = month_bounds(int(year), start_month + 2)
            return start, end
        if freq == "A":
            return annual_bounds(int(text))
    except (ValueError, AttributeError) as exc:
        raise AdapterError(
            f"unparseable TIME_PERIOD {raw!r} for FREQ {freq!r}"
        ) from exc
    raise AdapterError(f"unsupported FREQ code: {freq!r}")


class EcbSdmxAdapter:
    """Parse one ECB SDMX flow delivered as ``format=csvdata``."""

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
    ) -> AdapterResult:
        text = payload.decode("utf-8", "replace")
        reader = csv.DictReader(io.StringIO(text))

        if not reader.fieldnames:
            raise AdapterError("ECB CSV has no header row")

        required = {"TIME_PERIOD", "OBS_VALUE", "FREQ"}
        missing = required - set(reader.fieldnames)
        if missing:
            raise AdapterError(
                f"ECB CSV is missing required columns: {sorted(missing)}"
            )

        observations = []
        rows_seen = 0

        for position, row in enumerate(reader, start=2):
            # DictReader yields a fully-empty row for a trailing newline.
            if not any((value or "").strip() for value in row.values()):
                continue

            freq = (row.get("FREQ") or "").strip()
            if freq not in _FREQ_MAP:
                raise AdapterError(f"row {position}: unsupported FREQ {freq!r}")

            raw_time = (row.get("TIME_PERIOD") or "").strip()
            if not raw_time:
                raise AdapterError(f"row {position}: missing TIME_PERIOD")

            period_start, period_end = _parse_time_period(freq, raw_time)
            value = parse_optional_float(row.get("OBS_VALUE"))
            rows_seen += 1

            source_series_id = (row.get("KEY") or "").strip() or None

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
                    frequency=_FREQ_MAP[freq],
                    # ECB reference rates are published the same day; longer
                    # series inherit their own period end.
                    available_at=period_end,
                    retrieved_at=retrieved_at,
                    source_id=SOURCE_ID,
                    source_series_id=source_series_id,
                    provenance_url=provenance_url,
                    raw_checksum=raw_checksum,
                )
            )

        if rows_seen == 0:
            raise AdapterError("ECB CSV contained a header but no data rows")

        descriptors = [
            standard_descriptor(
                series_id=series_id,
                name=indicator,
                entity=entity,
                indicator=indicator,
                unit=unit,
                frequency=observations[0].frequency,
                source_id=SOURCE_ID,
                source_series_id=observations[0].source_series_id or "",
                attribution=ATTRIBUTION,
                docs_url=DOCS_URL,
            )
        ]

        return AdapterResult(
            observations=observations,
            descriptors=iter_descriptors(descriptors),
        )


def build_reference_rate_url(currency: str, last_n_obs: int = 250) -> str:
    """Canonical ECB reference-rate URL for one currency against the euro."""
    from urllib.parse import urlencode

    flow = f"EXR/D.{currency}.EUR.SP00.A"
    base = f"https://data-api.ecb.europa.eu/service/data/{flow}"
    return f"{base}?{urlencode({'format': 'csvdata', 'lastNObs': last_n_obs})}"
