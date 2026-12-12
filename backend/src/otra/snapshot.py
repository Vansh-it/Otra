"""Snapshot publisher: turns canonical observations into frontend-shaped JSON.

The frozen Astro frontend consumes a fixed JSON shape (``src/types/index.ts``).
This module is the only place that translates OTRA's canonical
:class:`~otra.observations.Observation` records into that exact contract, so the
translation rules live in one auditable spot rather than being scattered across
pages.

Four things it guarantees:

* **Native cadence, stated honestly.** A series' ``frequency`` is the cadence
  the *provider* publishes at (World Bank growth is ``annual``, Treasury and
  CoinGecko are ``daily``, CPI is ``monthly``). Month-end alignment is a
  separate, explicitly published choice (``alignment: 'monthly'``): points are
  dated on calendar month-ends so cross-series comparison has one shared grid.
  The alignment choice - how an annual figure maps onto a month - is
  documented, deterministic and disclosed - see :func:`align_to_month_ends`.
  Alignment never rewrites the declared cadence, and a consumer can always
  recover the provider's own frequency from ``frequency``/``nativeFrequency``.

* **Exact provenance.** The observation that *wins* a month-end slot is the
  single source of that point's ``value``, ``availableAt``, ``sourceId``,
  ``status`` and ``revision``. Metadata is never taken from a different row
  than the value it describes.

* **No invented data.** A genuine missing observation (``value is None``) is
  dropped, never published as ``0`` and never forward-filled. If a series has
  no real observations the publisher emits it with an empty ``points`` list and
  ``status: 'unavailable'`` so the UI shows its empty state rather than a flat
  line at zero.

* **Tamper-evident, atomic publication.** Files are written via temp-file +
  rename (no partial file ever looks complete), then a SHA-256 manifest is
  written last. :func:`verify_snapshot` re-hashes every file so a consumer can
  detect any post-publication edit.

Point status mapping (see :func:`point_status`), derived from the canonical
observation schema - ``status`` x ``validation`` x ``revision``:

=========================  ==========  ==========  ==================
Canonical observation       ``revision``           Published point
=========================  ==========  ==========  ==================
``illustrative``            any                     ``illustrative``
``provisional``             any                     ``provisional``
``final`` + validation bad  0                       ``provisional``
``final``                   > 0                     ``revised``
``final``                   0                       ``observed``
=========================  ==========  ==========  ==================

Every point that is settled and never revised reads ``observed`` - being final
is *not* the same as having been revised, so final data is never labelled
``revised`` just because it is final. Provisional and illustrative points are
never collapsed into ``observed``.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from otra.security.hashing import checksum_file, write_manifest

SCHEMA_VERSION = "1"
#: Points are dated on calendar month-ends so cross-series comparison has one
#: shared grid. This is an **alignment** choice only: each series' real cadence
#: is published in ``frequency`` (its native cadence) and ``nativeFrequency``.
ALIGNMENT_FREQUENCY = "monthly"
#: Kept as an alias for the published top-level field, which describes the
#: alignment grid rather than any series' native cadence.
PUBLISHED_FREQUENCY = ALIGNMENT_FREQUENCY

#: The four point statuses the frontend understands. ``observed`` is settled
#: provider data that was never revised; ``revised`` was actually revised at
#: least once; ``provisional`` is sourced but not yet settled or validated;
#: ``illustrative`` is synthetic and must never read as measured.
FRONTEND_OBSERVED = "observed"
FRONTEND_REVISED = "revised"
FRONTEND_PROVISIONAL = "provisional"
FRONTEND_ILLUSTRATIVE = "illustrative"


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

    triples = [(period, value, None) for period, value in pairs]
    return [(anchor, value) for anchor, value, _payload in _align(triples)]


def _sort_key(triple: tuple[date, float | None, Any]) -> tuple[date, int, float]:
    """Oldest period first; within a period a value ranks above a gap.

    Written as an explicit key so a ``None`` value is never compared with a
    ``float`` (which would raise) and the order never depends on the input
    order of equal rows.
    """
    period, value, _payload = triple
    return (period, 0 if value is None else 1, 0.0 if value is None else value)


def _align(
    triples: Sequence[tuple[date, float | None, Any]],
) -> list[tuple[date, float | None, Any]]:
    """Collapse ``(period, value, payload)`` onto month-ends, **keeping the
    payload of the winning row**.

    The winner is the observation whose value the published point carries, so a
    caller can take ``availableAt``/``sourceId``/``status``/``revision`` from
    exactly the same row as the value. Rules, identical to
    :func:`align_to_month_ends`:

    * a real value replaces whatever is stored for that month;
    * a gap never regresses an existing real value (the earlier real
      observation, and its metadata, survive);
    * a gap in a month with no real value is kept as ``None`` so the gap stays
      visible.
    """
    values: dict[date, float | None] = {}
    payload: dict[date, Any] = {}
    for period, value, item in sorted(triples, key=_sort_key):
        anchor = month_end(period)
        if value is not None or anchor not in values:
            values[anchor] = value
            payload[anchor] = item
    return [(anchor, values[anchor], payload[anchor]) for anchor in sorted(values)]


def point_status(*, status: str, validation: str, revision: int = 0) -> str:
    """Map canonical ``(status, validation, revision)`` to a frontend point state.

    The four frontend states are distinct and none of them is implied by
    another:

    * ``illustrative`` - synthetic data. Never published from a sourced
      observation and never collapsed into ``observed``.
    * ``provisional`` - sourced but not settled: either the provider still
      marks it provisional, or our own validation has not accepted it.
    * ``revised`` - settled data that has actually been revised at least once
      (``revision > 0``).
    * ``observed`` - settled, validated, and never revised. This is the normal
      state of a final observation; *final does not mean revised*.

    ``validation='failed'`` with a ``final`` status is reported as
    ``provisional`` rather than ``observed``: a failed validation check is not
    settled data and must never present as measured-and-verified.
    """
    if status == "illustrative":
        return FRONTEND_ILLUSTRATIVE
    if status == "provisional":
        return FRONTEND_PROVISIONAL
    if status == "final":
        if revision > 0:
            return FRONTEND_REVISED
        if validation == "failed":
            return FRONTEND_PROVISIONAL
        return FRONTEND_OBSERVED
    # Unknown canonical status: refuse to claim it is measured data.
    return FRONTEND_PROVISIONAL


#: Cadence order used to pick a mixed series' headline frequency: the finest
#: cadence wins a tie, otherwise the most common cadence in the rows wins.
_FREQUENCY_RANK: dict[str, int] = {
    "daily": 0,
    "weekly": 1,
    "monthly": 2,
    "quarterly": 3,
    "annual": 4,
    "event": 5,
}


def primary_frequency(counts: Mapping[str, int]) -> str:
    """Headline native cadence for a series published at mixed cadences.

    The most frequently occurring cadence wins; ties go to the finest cadence so
    a series that is mostly annual with a few monthly prints reads ``monthly``
    only when monthly is genuinely the most common. Returns ``"monthly"`` for an
    empty mapping (an unpublished series has no cadence to declare).
    """
    if not counts:
        return ALIGNMENT_FREQUENCY
    return min(
        counts,
        key=lambda name: (-counts[name], _FREQUENCY_RANK.get(name, 99), name),
    )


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
    are dropped from ``points``. The published ``frequency`` is the cadence the
    provider actually publishes at; ``alignment`` states the separate month-end
    grid the point *dates* sit on, and ``nativeFrequency`` lists every native
    cadence present when rows are mixed.

    Every point's ``value`` and all of its observation-specific metadata come
    from the one row that won that month-end slot.
    """
    rows = [o for o in observations if o.series_id == series_id]
    rows.sort(key=lambda o: o.period_end)

    cadence_counts: dict[str, int] = {}
    for row in rows:
        name = row.frequency.value
        cadence_counts[name] = cadence_counts.get(name, 0) + 1
    native_frequencies = sorted(cadence_counts)

    pairs = [(o.period_end, o.value, o) for o in rows]
    aligned = _align(pairs)

    # An unfinished calendar month has no month-end observation yet. Anchoring
    # its daily values forward would publish a point dated in the future (e.g.
    # a 30 October Bitcoin print labelled 31 October), so the incomplete month
    # is withheld until it ends.
    through = publish_through or datetime.now(timezone.utc).date()

    points: list[dict[str, Any]] = []
    for anchor, value, source_row in aligned:
        if anchor > through:
            continue
        if value is None:
            # Genuine gap: never published as 0, never forward-filled.
            continue
        # ``source_row`` is the observation that carried this value, so every
        # field below describes *this* row - not the first or last other row
        # that happens to share the month.
        available_at = max(source_row.available_at, anchor)
        points.append(
            {
                "date": anchor.isoformat(),
                "value": value,
                "availableAt": available_at.isoformat(),
                "sourceId": source_row.source_id or "unknown",
                "unit": unit,
                "status": point_status(
                    status=source_row.status.value,
                    validation=source_row.validation.value,
                    revision=getattr(source_row, "revision", 0),
                ),
                "revision": int(getattr(source_row, "revision", 0)),
            }
        )

    return {
        "id": series_id,
        "label": label,
        "unit": unit,
        "frequency": primary_frequency(cadence_counts),
        "alignment": ALIGNMENT_FREQUENCY,
        "points": points,
        "sourceIds": list(source_ids) if source_ids else sorted(
            {o.source_id for o in rows if o.source_id}
        ),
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
        # ``frequency`` describes the **point-date grid** every series is
        # anchored to (the frozen contract's shared month-end axis). It is not
        # a claim about any series' cadence: each series publishes its own
        # native ``frequency`` and ``alignment``.
        "frequency": PUBLISHED_FREQUENCY,
        "alignment": ALIGNMENT_FREQUENCY,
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
