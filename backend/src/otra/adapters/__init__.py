"""Source adapters.

Each adapter parses one provider's payload into canonical observations. Adapters
are pure (bytes in, records out) and never fabricate data: a value the provider
omits becomes ``None``, never ``0`` and never an interpolation.
"""

from otra.adapters.base import (
    Adapter,
    AdapterError,
    AdapterResult,
    parse_optional_float,
)
from otra.adapters.treasury import TreasuryYieldCurveAdapter
from otra.adapters.world_bank import WorldBankAdapter

__all__ = [
    "Adapter",
    "AdapterError",
    "AdapterResult",
    "TreasuryYieldCurveAdapter",
    "WorldBankAdapter",
    "parse_optional_float",
]
