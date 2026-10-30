"""Snapshot publisher: turns canonical observations into frontend-shaped JSON.

The frozen Astro frontend consumes a fixed JSON shape (``src/types/index.ts``).
This module is the only place that translates OTRA's canonical
:class:`~otra.observations.Observation` records into that exact contract, so the
translation rules live in one auditable spot rather than being scattered across
pages.

Three things it guarantees:

* **Month-end alignment.** The frontend pins ``frequency: 'monthly'``, but real
  sources are not all monthly - World Bank growth/credit/trade/fiscal are annual
  and Treasury/CoinGecko/ECB are daily. Rather than lie about the cadence or
  force the frontend to widen its frozen type, this publisher resamples every
  series onto calendar month-ends and records each series' **native**
  frequency in its metadata. A point's ``date`` is therefore the month-end its
  period belongs to, never an interpolated mid-month value. The alignment
  choice (how an annual figure maps onto a month) is documented, deterministic
  and disclosed - see :func:`align_to_month_ends`.

* **No invented data.** A genuine missing observation (``value is None``) is
  dropped, never published as ``0`` and never forward-filled. If a series has
  no real observations the publisher emits it with an empty ``points`` list and
  ``status: 'unavailable'`` so the UI shows its empty state rather than a flat
  line at zero.

* **Tamper-evident, atomic publication.** Files are written via temp-file +
  rename (no partial file ever looks complete), then a SHA-256 manifest is
  written last. :func:`verify_snapshot` re-hashes every file so a consumer can
  detect any post-publication edit.

Point status mapping: an observation that is ``final`` and ``validated`` is
published as ``'revised'`` (the frontend's "real, settled data" state);
``provisional``/``illustrative``/unvalidated observations are published as
``'illustrative'``. This mirrors the frontend's own distinction between settled
and not-yet-settled data, and never lets an unvalidated figure masquerade as
final.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from otra.security.hashing import checksum_file, write_manifest

SCHEMA_VERSION = "1"
#: Published series always carry the frontend's frozen monthly cadence.
PUBLISHED_FREQUENCY = "monthly"

_FRONTEND_REVISED = "revised"
_FRONTEND_ILLUSTRATIVE = "illustrative"


def month_end(d: date) -> date:
    """The last day of the calendar month containing ``d``."""
    if d.month == 12:
        return date(d.year, 12, 31)
    # First day of next month, minus one day.
    return date(d.year, d.month + 1, 1).fromordinal(
        date(d.year, d.month + 1, 1).toordinal() - 1
    )


def align_to_month_ends(
    pairs: Sequence[tuple[date, float | None]],
    *,
    how: str = "period_end",
) -> list[tuple[date, float | None]]:
    """Resample ``(period_end, value)`` pairs onto calendar month-ends.

    Multiple observations in one calendar month collapse to a single month-end
    point. ``how='period_end'`` keeps the latest observation in the month (the
    conventional choice for a flow or level measured at month end); the collapse
    is deterministic, so re-publishing the same inputs yields an identical file.

    Genuine gaps (``value is None``) are preserved through the collapse: a month
    whose observations are all ``None`` stays ``None`` rather than being dropped
    or zero-filled. This keeps the gap visible in the published series.
    """
    if how != "period_end":
        raise ValueError(f"unsupported alignment: {how!r}")

    collapsed: dict[date, float | None] = {}
    for period, value in sorted(pairs):
        anchor = month_end(period)
        # Later periods win within a month (pairs are sorted ascending, so this
        # assignment overwrites with the most recent observation). A real value
        # is never regressed to None by a later gap.
        if value is not None or anchor not in collapsed:
            collapsed[anchor] = value
    return sorted(collapsed.items())


def point_status(*, status: str, validation: str) -> str:
    """Map canonical (status, validation) to the frontend's two-state status."""
    if status == "final" and validation == "validated":
        return _FRONTEND_REVISED
    return _FRONTEND_ILLUSTRATIVE


def build_series(
    series_id: str,
    observations: Iterable[Any],
    *,
    label: str,
    unit: str,
    source_ids: Sequence[str] | None = None,
    publish_through: date | None = None,
) -> dict[str, Any]:
    """Build one frontend ``Series`` from canonical observations.

    ``observations`` are :class:`~otra.observations.Observation` records (or any
    object with the same attributes) for a single ``series_id``. Genuine gaps
    are dropped from ``points``; the series' native frequency and provenance are
    preserved in the returned metadata even though the cadence is published as
    monthly.
    """
    rows = [o for o in observations if o.series_id == series_id]
    rows.sort(key=lambda o: o.period_end)

    native_frequencies = sorted({o.frequency.value for o in rows})
    real_source_ids = sorted({o.source_id for o in rows if o.source_id})

    pairs = [(o.period_end, o.value) for o in rows]
    aligned = align_to_month_ends(pairs)

    # An unfinished calendar month has no month-end observation yet. Anchoring
    # its daily values forward would publish a point dated in the future (e.g.
    # a 30 October Bitcoin print labelled 31 October), so the incomplete month
    # is withheld until it ends.
    through = publish_through or datetime.now(timezone.utc).date()

    points: list[dict[str, Any]] = []
    for anchor, value in aligned:
        if anchor > through:
            continue
        if value is None:
            # Genuine gap: never published as 0, never forward-filled.
            continue
        # availableAt mirrors the source's own availability for that period.
        source_row = next(
            (o for o in rows if month_end(o.period_end) == anchor and o.value is not None),
            None,
        )
        # Conservative visibility: a month-end anchor is treated as knowable at
        # the later of its own month-end and the source's publication date, so
        # collapsing a daily observation onto a month-end never produces a point
        # that claims to be available before the date it is labelled with.
        available_at = max(source_row.available_at, anchor) if source_row else anchor
        status = (
            point_status(status=source_row.status.value, validation=source_row.validation.value)
            if source_row
            else _FRONTEND_ILLUSTRATIVE
        )
        points.append(
            {
                "date": anchor.isoformat(),
                "value": value,
                "availableAt": available_at.isoformat(),
                "sourceId": source_row.source_id if source_row and source_row.source_id else "unknown",
                "unit": unit,
                "status": status,
            }
        )

    return {
        "id": series_id,
        "label": label,
        "unit": unit,
        "frequency": PUBLISHED_FREQUENCY,
        "points": points,
        "sourceIds": list(source_ids) if source_ids else real_source_ids,
        "nativeFrequency": native_frequencies[0] if len(native_frequencies) == 1 else native_frequencies,
        "status": "available" if points else "unavailable",
    }


def build_snapshot(
    store: Any,
    *,
    labels: Mapping[str, str] | None = None,
    units: Mapping[str, str] | None = None,
    registry: Any | None = None,
) -> dict[str, Any]:
    """Assemble the full frontend snapshot from an observation store.

    ``labels``/``units`` optionally override the human label and unit per
    ``series_id``; otherwise the descriptor's own values are used. A series with
    no real observations is still emitted (``status: 'unavailable'``) so the
    frontend can render an explicit empty state instead of silently omitting it.
    """
    labels = labels or {}
    units = units or {}
    descriptors = {d.series_id: d for d in store.series_descriptors()}

    series_payloads: list[dict[str, Any]] = []
    for series_id, descriptor in descriptors.items():
        observations = store.read_series(series_id)
        payload = build_series(
            series_id,
            observations,
            label=labels.get(series_id, descriptor.name),
            unit=units.get(series_id, descriptor.unit),
        )
        series_payloads.append(payload)

    series_payloads.sort(key=lambda s: s["id"])

    # Computed layer. Imported lazily so ``snapshot`` stays importable from
    # ``derived`` (which is the other direction of a small, deliberate cycle)
    # and so the trust-critical publisher does not depend on analytics at
    # import time.
    from otra.derived import build_freshness, build_signals, build_yield_curve

    signals_payload = build_signals(store, registry)
    curve_payload = build_yield_curve(store)
    freshness_payload = build_freshness(store)

    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    return {
        "schema_version": SCHEMA_VERSION,
        "generated_at": now,
        "frequency": PUBLISHED_FREQUENCY,
        "series": series_payloads,
        "signals": signals_payload,
        "yieldCurve": curve_payload,
        "freshness": freshness_payload,
    }


def write_snapshot(snapshot: Mapping[str, Any], directory: Path | str) -> Path:
    """Atomically write the snapshot JSON plus its SHA-256 manifest.

    The manifest is written last, so a crash mid-publication cannot leave a
    manifest that claims files which were never fully written.
    """
    target = Path(directory)
    target.mkdir(parents=True, exist_ok=True)

    name = "snapshot.json"
    body = json.dumps(snapshot, indent=2, sort_keys=True)
    tmp = target / (name + ".tmp")
    tmp.write_text(body, encoding="utf-8")
    tmp.replace(target / name)

    write_manifest(target, [name], {"schema_version": SCHEMA_VERSION})
    return target / name


def verify_snapshot(directory: Path | str) -> tuple[bool, list[str]]:
    """Re-hash published files against the manifest.

    Returns ``(ok, problems)``. A missing manifest, a checksum mismatch or an
    undeclared file is reported as a problem rather than silently passing.
    """
    from otra.security.hashing import verify_manifest

    target = Path(directory)
    ok, problems = verify_manifest(target)
    # Cross-check the snapshot's own schema_version for an extra guard.
    snapshot_path = target / "snapshot.json"
    if ok and snapshot_path.is_file():
        try:
            payload = json.loads(snapshot_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            return False, problems + [f"snapshot unreadable: {exc}"]
        if payload.get("schema_version") != SCHEMA_VERSION:
            problems.append(
                f"schema_version mismatch: {payload.get('schema_version')!r} != {SCHEMA_VERSION!r}"
            )
            ok = False
    return ok, problems


def snapshot_checksum(directory: Path | str) -> str:
    """SHA-256 of the published snapshot file, for provenance linking."""
    return checksum_file(Path(directory) / "snapshot.json")
