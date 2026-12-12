"""Ingestion pipeline: fetch -> capture raw -> parse -> store canonical.

This is the only place that touches both the network and the observation
database, and it does so in a fixed order so provenance is never lost:

1. **Fetch** through the hardened :class:`~otra.http.Fetcher` (TLS verified,
   URL validated, size-capped, bounded retries).
2. **Capture** the response *verbatim* via :class:`~otra.raw.RawStore` before
   any parsing, so every stored observation can be traced to exact bytes.
3. **Parse** through the source's adapter, which turns provider bytes into
   canonical :class:`~otra.observations.Observation` records.
4. **Store** idempotently via :class:`~otra.store.ObservationStore` (keyed
   upserts, so a re-run refreshes rather than duplicating).

Failure handling is deliberate: one job failing (network blip, provider error,
malformed payload) is **recorded and does not abort the other jobs**, because a
scheduled run should still refresh every healthy source. The run's outcome is
summarised in a :class:`RunReport` with per-job results, so a caller or the CLI
can decide whether to treat a partial run as a failure.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Iterable, Mapping, Sequence

from otra.adapters.base import AdapterError
from otra.http import Fetcher
from otra.jobs import JobSpec
from otra.raw import RawStore
from otra.store import ObservationStore

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class JobOutcome:
    """Result of a single job within a run."""

    job_id: str
    source_id: str
    ok: bool
    observations: int = 0
    gaps: int = 0
    raw_sha256: str | None = None
    error: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "source_id": self.source_id,
            "ok": self.ok,
            "observations": self.observations,
            "gaps": self.gaps,
            "raw_sha256": self.raw_sha256,
            "error": self.error,
        }


@dataclass
class RunReport:
    """Aggregate outcome of one pipeline run over many jobs."""

    started_at: datetime
    finished_at: datetime | None = None
    outcomes: list[JobOutcome] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return bool(self.outcomes) and all(o.ok for o in self.outcomes)

    @property
    def total_observations(self) -> int:
        return sum(o.observations for o in self.outcomes)

    @property
    def total_gaps(self) -> int:
        return sum(o.gaps for o in self.outcomes)

    @property
    def failures(self) -> list[JobOutcome]:
        return [o for o in self.outcomes if not o.ok]

    def as_dict(self) -> dict[str, Any]:
        return {
            "started_at": self.started_at.isoformat(),
            "finished_at": self.finished_at.isoformat() if self.finished_at else None,
            "ok": self.ok,
            "total_observations": self.total_observations,
            "total_gaps": self.total_gaps,
            "jobs": [o.as_dict() for o in self.outcomes],
        }


class Pipeline:
    """Orchestrates ingestion jobs against a fetcher, raw store and DB store."""

    def __init__(
        self,
        *,
        fetcher: Fetcher,
        raw_store: RawStore,
        store: ObservationStore,
        settings: Mapping[str, Any] | None = None,
    ) -> None:
        self._fetcher = fetcher
        self._raw_store = raw_store
        self._store = store
        # Plain mapping so tests can inject {ENV_VAR: "value"} without a Settings.
        self._env: Mapping[str, Any] = dict(settings or {})

    # -- env lookup -----------------------------------------------------

    def _lookup_env(self, name: str) -> Any:
        """Resolve an env-var name against the injected mapping, case-insensitively.

        ``Pipeline`` may be handed ``os.environ`` (upper-case keys) or
        ``Settings.model_dump()`` (lower-case field names such as
        ``fred_api_key``). Provider names are canonical upper-case, so accept
        either spelling rather than silently reporting a configured key as
        missing.
        """
        if name in self._env:
            return self._env[name]
        lowered = name.lower()
        for candidate, value in self._env.items():
            if str(candidate).lower() == lowered:
                return value
        return None

    # -- single job -----------------------------------------------------

    def run_job(self, job: JobSpec) -> JobOutcome:
        """Fetch, capture, parse and store one job. Raises on failure."""
        url = job.require_url()

        # Auth: if the job needs a key, it must be present. Never silently skip.
        if job.auth_env_var:
            key = self._lookup_env(job.auth_env_var)
            if not key:
                raise PermissionError(
                    f"job {job.job_id}: missing API key in {job.auth_env_var}"
                )

        result = self._fetcher.get(url, expect_content_types=job.content_types)
        retrieved_at = datetime.now(timezone.utc)

        capture = self._raw_store.store(
            source_id=job.source_id,
            series_id=job.job_id,
            request_key=job.job_id,
            payload=result.content,
            content_type=result.content_type or "application/octet-stream",
            fetched_at=retrieved_at,
        )

        adapter = job.adapter_factory()
        parsed = adapter.parse(
            result.content,
            retrieved_at=retrieved_at,
            raw_checksum=capture.sha256,
            provenance_url=url,
            **job.parse_kwargs,
        )

        if parsed.descriptors:
            self._store.upsert_series(parsed.descriptors)
        written = self._store.upsert(parsed.observations)
        log.info(
            "job %s stored %d observations (%d gaps, raw sha256 %s)",
            job.job_id,
            written,
            parsed.gaps,
            capture.sha256[:12],
        )

        return JobOutcome(
            job_id=job.job_id,
            source_id=job.source_id,
            ok=True,
            observations=written,
            gaps=parsed.gaps,
            raw_sha256=capture.sha256,
        )

    # -- many jobs ------------------------------------------------------

    def run(
        self,
        jobs: Iterable[JobSpec],
        *,
        on_error: Callable[[JobSpec, Exception], None] | None = None,
    ) -> RunReport:
        """Run every job; a failing job is recorded, not fatal to the rest."""
        report = RunReport(started_at=datetime.now(timezone.utc))
        for job in jobs:
            try:
                outcome = self.run_job(job)
            except (AdapterError, PermissionError, ValueError, OSError) as exc:
                log.warning("job %s failed: %s", job.job_id, exc)
                outcome = JobOutcome(
                    job_id=job.job_id, source_id=job.source_id, ok=False, error=str(exc)
                )
                if on_error is not None:
                    on_error(job, exc)
            # Transport errors come from otra.http; catch broadly for those.
            except Exception as exc:  # noqa: BLE001 - one bad source must not sink the run
                log.warning("job %s failed: %s", job.job_id, exc)
                outcome = JobOutcome(
                    job_id=job.job_id, source_id=job.source_id, ok=False, error=str(exc)
                )
                if on_error is not None:
                    on_error(job, exc)
            report.outcomes.append(outcome)
        report.finished_at = datetime.now(timezone.utc)
        log.info(
            "run finished: %d/%d jobs ok, %d observations, %d failures",
            sum(1 for o in report.outcomes if o.ok),
            len(report.outcomes),
            report.total_observations,
            len(report.failures),
        )
        return report

    def run_ids(self, jobs: Sequence[JobSpec], job_ids: Sequence[str]) -> RunReport:
        """Run only the named jobs (used by the CLI's ``--only`` filter)."""
        wanted = set(job_ids)
        selected = [j for j in jobs if j.job_id in wanted]
        missing = wanted - {j.job_id for j in selected}
        if missing:
            raise ValueError(f"unknown job ids: {sorted(missing)}")
        return self.run(selected)
