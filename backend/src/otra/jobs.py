"""Ingestion jobs: a declarative description of "how to pull one series".

A :class:`JobSpec` is the bridge between the static registries in
``backend/config/*.json`` and the code that actually fetches and parses. It
carries everything a run needs:

* the **URL** to request (already validated by the HTTP layer),
* the **auth** requirement (so a missing key fails loudly, never silently),
* the **adapter** to parse the bytes with, plus the **per-source keyword
  arguments** that adapter's ``parse`` needs (entity, series_id, unit, and for
  Eurostat the expected geo/coicop used to assert the response matches the
  request).

Jobs are *constructed*, never hand-written per run, so a new source is added by
writing an adapter and registering one spec - not by editing orchestration code.
Nothing here touches the network or storage; :mod:`otra.pipeline` does that.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from otra.adapters.base import Adapter


@dataclass(frozen=True)
class JobSpec:
    """One fetchable unit: a single provider request producing one or more series."""

    #: Stable job identifier, used for logging, locking and raw-capture keys.
    job_id: str
    #: Registry source id (``data_sources.json``); ties the run to provenance.
    source_id: str
    #: Fully-built HTTPS URL to request.
    url: str
    #: Zero-arg callable returning a configured adapter instance.
    adapter_factory: Callable[[], Adapter]
    #: Keyword arguments forwarded to ``adapter.parse`` beyond the common ones
    #: (``retrieved_at``, ``raw_checksum``, ``provenance_url``).
    parse_kwargs: dict[str, Any] = field(default_factory=dict)
    #: Environment variable holding the API key, if the source requires auth.
    auth_env_var: str | None = None
    #: Media types the provider may legitimately return (e.g. ``("application/json",)``).
    #: The HTTP layer refuses an HTML error page or an unexpected binary body
    #: before an adapter ever sees the bytes. Empty means "not specified": only
    #: the universal HTML/binary refusals apply.
    content_types: tuple[str, ...] = ()
    #: Optional human note surfaced in run logs (e.g. "annual average skipped").
    note: str | None = None

    def require_url(self) -> str:
        if not self.url or not self.url.startswith("https://"):
            raise ValueError(f"job {self.job_id}: refusing non-HTTPS url {self.url!r}")
        return self.url
