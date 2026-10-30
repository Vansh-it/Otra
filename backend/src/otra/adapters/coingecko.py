"""CoinGecko market-chart adapter.

Parses the ``/coins/{id}/market_chart`` response for a single asset (Bitcoin).
The endpoint returns parallel arrays; this adapter reads only ``prices``.

Timestamps are Unix **milliseconds** at UTC midnight for daily granularity.
They are converted to a UTC date; the adapter never trusts the local timezone,
so a run in any timezone yields identical periods.

Guarantees
----------
* A malformed entry (wrong arity, non-numeric, negative price) raises rather
  than being dropped or defaulted to ``0``.
* Only the asset actually requested is emitted; there is no silent substitution
  of a different instrument.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timezone

from otra.adapters.base import (
    AdapterError,
    AdapterResult,
    build_observation,
    iter_descriptors,
    parse_optional_float,
    standard_descriptor,
)
from otra.observations import Frequency

SOURCE_ID = "coingecko"
DOCS_URL = "https://docs.coingecko.com/reference/coins-market_chart"
ATTRIBUTION = "CoinGecko"

_MILLISECONDS_PER_DAY = 86_400_000


def _utc_date_from_millis(raw: object) -> date:
    """Convert a Unix-milliseconds timestamp to its UTC date."""
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        raise AdapterError(f"timestamp must be numeric, got {raw!r}")
    millis = int(raw)
    # Guard against seconds/microseconds being passed by mistake.
    if millis < 10**11:
        raise AdapterError(
            f"timestamp {millis} looks like seconds, expected milliseconds"
        )
    if millis > 10**14:
        raise AdapterError(
            f"timestamp {millis} looks like microseconds, expected milliseconds"
        )
    return datetime.fromtimestamp(millis / 1000.0, tz=timezone.utc).date()


class CoinGeckoMarketChartAdapter:
    """Parse one CoinGecko ``market_chart`` response."""

    source_id = SOURCE_ID

    def parse(
        self,
        payload: bytes,
        *,
        retrieved_at: datetime,
        raw_checksum: str,
        provenance_url: str,
        coin_id: str,
        series_id: str,
        vs_currency: str = "usd",
    ) -> AdapterResult:
        try:
            document = json.loads(payload.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise AdapterError(f"CoinGecko response is not valid JSON: {exc}") from exc

        if not isinstance(document, dict):
            raise AdapterError("CoinGecko response must be a JSON object")

        prices = document.get("prices")
        if prices is None:
            raise AdapterError("CoinGecko response is missing 'prices'")
        if not isinstance(prices, list):
            raise AdapterError("'prices' must be a list")
        if not prices:
            raise AdapterError("'prices' is empty")

        unit = vs_currency.upper()
        observations = []
        seen_dates: set[date] = set()

        for position, entry in enumerate(prices):
            if not isinstance(entry, (list, tuple)) or len(entry) != 2:
                raise AdapterError(
                    f"price entry {position} must be [timestamp, price], got {entry!r}"
                )
            raw_ts, raw_price = entry
            day = _utc_date_from_millis(raw_ts)
            value = parse_optional_float(raw_price)

            if value is not None and value < 0:
                raise AdapterError(
                    f"price entry {position} is negative: {value!r}"
                )

            # The API can return several points for one day at finer
            # granularity; keep the last for that day rather than emitting a
            # duplicate period the store would reject.
            if day in seen_dates:
                for existing in reversed(observations):
                    if existing.period_end == day:
                        observations[observations.index(existing)] = build_observation(
                            series_id=series_id,
                            entity="Global",
                            indicator="bitcoin_price",
                            metric="level",
                            period_start=day,
                            period_end=day,
                            value=value,
                            unit=unit,
                            frequency=Frequency.DAILY,
                            available_at=day,
                            retrieved_at=retrieved_at,
                            source_id=SOURCE_ID,
                            source_series_id=coin_id,
                            provenance_url=provenance_url,
                            raw_checksum=raw_checksum,
                        )
                        break
                continue

            seen_dates.add(day)
            observations.append(
                build_observation(
                    series_id=series_id,
                    entity="Global",
                    indicator="bitcoin_price",
                    metric="level",
                    period_start=day,
                    period_end=day,
                    value=value,
                    unit=unit,
                    frequency=Frequency.DAILY,
                    available_at=day,
                    retrieved_at=retrieved_at,
                    source_id=SOURCE_ID,
                    source_series_id=coin_id,
                    provenance_url=provenance_url,
                    raw_checksum=raw_checksum,
                )
            )

        observations.sort(key=lambda o: o.period_end)

        descriptors = [
            standard_descriptor(
                series_id=series_id,
                name=f"Bitcoin (USD)",
                entity="Global",
                indicator="bitcoin_price",
                unit=unit,
                frequency=Frequency.DAILY,
                source_id=SOURCE_ID,
                source_series_id=coin_id,
                attribution=ATTRIBUTION,
                docs_url=DOCS_URL,
            )
        ]

        return AdapterResult(
            observations=observations,
            descriptors=iter_descriptors(descriptors),
        )


def build_market_chart_url(
    coin_id: str, vs_currency: str = "usd", days: int = 365, interval: str = "daily"
) -> str:
    """Canonical CoinGecko market_chart URL."""
    from urllib.parse import urlencode

    base = f"https://api.coingecko.com/api/v3/coins/{coin_id}/market_chart"
    return f"{base}?{urlencode({'vs_currency': vs_currency, 'days': days, 'interval': interval})}"
