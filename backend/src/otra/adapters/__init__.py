"""Source adapters.

Each adapter parses one provider's payload into canonical observations. Adapters
are pure (bytes in, records out) and never fabricate data: a value the provider
omits becomes ``None``, never ``0`` and never an interpolation.

Fixtures under ``tests/fixtures/`` are real provider payloads captured over
TLS, so the tests exercise genuine response shapes rather than samples.
"""

from otra.adapters.base import (
    Adapter,
    AdapterError,
    AdapterResult,
    parse_optional_float,
)
from otra.adapters.bls import BlsApiAdapter
from otra.adapters.coingecko import CoinGeckoMarketChartAdapter
from otra.adapters.ecb import EcbSdmxAdapter
from otra.adapters.eurostat import EurostatJsonStatAdapter
from otra.adapters.fred import FredObservationsAdapter
from otra.adapters.treasury import TreasuryYieldCurveAdapter
from otra.adapters.world_bank import WorldBankAdapter

__all__ = [
    "Adapter",
    "AdapterError",
    "AdapterResult",
    "BlsApiAdapter",
    "CoinGeckoMarketChartAdapter",
    "EcbSdmxAdapter",
    "EurostatJsonStatAdapter",
    "FredObservationsAdapter",
    "TreasuryYieldCurveAdapter",
    "WorldBankAdapter",
    "parse_optional_float",
]
