"""Validated financial context for the models.

The browser is never trusted for numbers. It sends a route, an explanation id
and (optionally) series identifiers; every value placed in the prompt is read
from the published snapshot on the server.

Only a small, relevant slice is sent: a handful of series with their latest
observations, not the 8,000-point snapshot.
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .errors import AIError, SnapshotUnavailable

BACKEND_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SNAPSHOT = BACKEND_ROOT / "snapshots" / "snapshot.json"
DEFAULT_MANIFEST = BACKEND_ROOT / "snapshots" / "manifest.json"
HISTORY_CONFIG = BACKEND_ROOT / "config" / "historical_events.json"
TIMES_LATEST = BACKEND_ROOT / "snapshots" / "times" / "latest.json"
TIMES_HISTORY = BACKEND_ROOT / "snapshots" / "times" / "history.json"

_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_SAFE_ID = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,79}$")

# Route prefix -> snapshot prefix. Deliberately explicit: guessing would put
# the wrong country's data in front of the model.
ECONOMY_PREFIXES: dict[str, tuple[str, ...]] = {
    "united-states": ("us.",),
    "china": ("cn.",),
    "germany": ("de.",),
    "japan": ("jp.",),
    "india": ("in.",),
    "united-kingdom": ("gb.",),
    "euro-area": ("ea20.", "ea."),
}

MARKET_SERIES: dict[str, tuple[str, ...]] = {
    "us-10y": ("mkt.us10y", "yc.us.10y"),
    "wti-crude": ("mkt.wti",),
    "dxy": ("mkt.dxy",),
    "bitcoin": ("crypto.bitcoin",),
}

# Pages such as /research describe a method or a historical dossier rather than
# one series. They still get a small, dated slice of the published snapshot so
# answers are grounded; the model is told these are headline indicators, not
# figures printed on that page.
OVERVIEW_SERIES: tuple[str, ...] = (
    "us.cpi_yoy",
    "us.gdp_growth",
    "us.unemployment",
    "us.policy_rate",
    "mkt.us10y",
    "mkt.dxy",
)

OVERVIEW_SIGNALS: tuple[str, ...] = (
    "disinflation",
    "labour-softening",
    "inflation-persistence",
    "restrictive-rates",
)

#: Concept aliases for internal retrieval. Explicit and auditable: a wrong
#: guess here would put the wrong country's data in front of the model.
SERIES_ALIASES: dict[str, tuple[str, ...]] = {
    "inflation": ("us.cpi_yoy", "ea20.hicp_inflation"),
    "consumer prices": ("us.cpi_yoy", "ea20.hicp_inflation"),
    "cpi": ("us.cpi_yoy",),
    "hicp": ("ea20.hicp_inflation",),
    "interest rate": ("us.policy_rate", "us.policy_rate_monthly"),
    "interest rates": ("us.policy_rate", "us.policy_rate_monthly"),
    "policy rate": ("us.policy_rate", "us.policy_rate_monthly"),
    "central bank": ("us.policy_rate", "us.policy_rate_monthly"),
    "central banks": ("us.policy_rate", "us.policy_rate_monthly"),
    "monetary policy": ("us.policy_rate", "us.policy_rate_monthly"),
    "fed funds": ("us.policy_rate", "us.policy_rate_monthly"),
    "federal reserve": ("us.policy_rate", "us.policy_rate_monthly"),
    "unemployment": ("us.unemployment",),
    "jobs": ("us.unemployment",),
    "labour market": ("us.unemployment",),
    "labor market": ("us.unemployment",),
    "gdp": ("us.gdp_growth", "cn.gdp_growth", "in.gdp_growth", "jp.gdp_growth", "de.gdp_growth", "gb.gdp_growth"),
    "growth": ("us.gdp_growth",),
    "recession": ("us.gdp_growth", "us.unemployment"),
    "money supply": ("us.m2_level",),
    "m2": ("us.m2_level",),
    "oil": ("mkt.wti",),
    "crude": ("mkt.wti",),
    "wti": ("mkt.wti",),
    "dollar": ("mkt.dxy",),
    "bitcoin": ("crypto.bitcoin",),
    "crypto": ("crypto.bitcoin",),
    "treasury": ("mkt.us10y", "yc.us.10y"),
    "10-year": ("mkt.us10y", "yc.us.10y"),
    "yield curve": ("yc.us.10y", "yc.us.2y", "yc.us.3m"),
    "debt": ("us.credit_to_gdp", "us.fiscal_balance"),
    "fiscal": ("us.fiscal_balance",),
    "current account": ("us.current_account",),
    "euro": ("ea.usd_per_eur",),
    "china": ("cn.gdp_growth", "cn.inflation", "cn.unemployment", "cn.credit_to_gdp"),
    "india": ("in.gdp_growth", "in.inflation", "in.unemployment", "in.credit_to_gdp"),
    "japan": ("jp.gdp_growth", "jp.inflation", "jp.unemployment"),
    "germany": ("de.gdp_growth", "de.inflation", "de.unemployment"),
    "uk": ("gb.gdp_growth", "gb.inflation", "gb.unemployment"),
    "britain": ("gb.gdp_growth", "gb.inflation", "gb.unemployment"),
    "united states": ("us.gdp_growth", "us.cpi_yoy", "us.unemployment", "us.policy_rate"),
    "us economy": ("us.gdp_growth", "us.cpi_yoy", "us.unemployment", "us.policy_rate"),
}

_FREQUENCY_TOLERANCE_DAYS: dict[str, float] = {
    "daily": 7,
    "weekly": 21,
    "monthly": 75,
    "quarterly": 180,
    "annual": 550,
}

_STOP_TOKENS = {
    "the", "and", "for", "what", "when", "where", "which", "with", "from", "that",
    "this", "today", "latest", "current", "about", "does", "have", "has", "are", "was",
    "were", "how", "why", "tell", "show", "give", "please", "otra", "publish",
}

SOURCE_LABELS: dict[str, str] = {
    "fred": "Federal Reserve Bank of St. Louis (FRED)",
    "world_bank": "World Bank",
    "us_treasury": "US Department of the Treasury",
    "bls": "US Bureau of Labor Statistics",
    "ecb": "European Central Bank",
    "eurostat": "Eurostat",
    "coingecko": "CoinGecko",
    "bis": "Bank for International Settlements",
}


def clean_text(value: str, limit: int = 200) -> str:
    cleaned = _CONTROL.sub(" ", value or "")
    return re.sub(r"\s+", " ", cleaned).strip()[:limit]


def is_safe_id(value: str) -> bool:
    return bool(_SAFE_ID.match(value or ""))


@dataclass(frozen=True)
class SeriesView:
    id: str
    label: str
    unit: str
    status: str
    native_frequency: str
    source_ids: tuple[str, ...]
    observations: int
    latest_date: str | None
    latest_value: float | None
    previous_date: str | None
    previous_value: float | None
    points: tuple[dict[str, Any], ...] = ()

    def window(self, limit: int = 48) -> list[dict[str, Any]]:
        """Latest observed points, oldest first, capped at ``limit``.

        Only settled observations are returned. Illustrative points are never
        presented as evidence, and a missing series stays empty rather than
        being filled with zeros.
        """
        return [dict(point) for point in self.points[-limit:]]

    def as_context(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "label": self.label,
            "unit": self.unit,
            "status": self.status,
            "native_frequency": self.native_frequency,
            "sources": list(self.source_ids),
            "observations": self.observations,
            "latest": (
                {"date": self.latest_date, "value": self.latest_value}
                if self.latest_date is not None
                else None
            ),
            "previous": (
                {"date": self.previous_date, "value": self.previous_value}
                if self.previous_date is not None
                else None
            ),
        }


class SnapshotView:
    """Read-only snapshot wrapper, reloaded when the file changes."""

    def __init__(self, path: Path = DEFAULT_SNAPSHOT, manifest: Path = DEFAULT_MANIFEST) -> None:
        self.path = path
        self.manifest_path = manifest
        self._lock = threading.Lock()
        self._stamp: tuple[int, int] | None = None
        self._generated_at = ""
        self._schema = ""
        self._hash = ""
        self._series: dict[str, SeriesView] = {}
        self._signals: dict[str, dict[str, Any]] = {}
        self._yield_curve: dict[str, Any] = {}

    # --- loading --------------------------------------------------------
    def ensure_loaded(self) -> None:
        try:
            stat = self.path.stat()
        except OSError as exc:
            raise SnapshotUnavailable("Published snapshot is unavailable") from exc
        stamp = (stat.st_mtime_ns, stat.st_size)
        if stamp == self._stamp:
            return
        with self._lock:
            if stamp == self._stamp:
                return
            raw = self.path.read_bytes()
            try:
                data = json.loads(raw)
            except ValueError as exc:
                raise SnapshotUnavailable("Published snapshot is unreadable") from exc
            self._hash = self._manifest_hash() or hashlib.sha256(raw).hexdigest()
            self._generated_at = str(data.get("generated_at") or "")
            self._schema = str(data.get("schema_version") or "")
            self._series = {}
            for item in data.get("series") or []:
                view = self._series_view(item)
                if view is not None:
                    self._series[view.id] = view
            self._signals = {
                str(s.get("id")): s
                for s in data.get("signals") or []
                if isinstance(s, dict) and s.get("id")
            }
            self._yield_curve = data.get("yieldCurve") or {}
            self._stamp = stamp

    def _manifest_hash(self) -> str:
        try:
            manifest = json.loads(self.manifest_path.read_bytes())
        except (OSError, ValueError):
            return ""
        if not isinstance(manifest, dict):
            return ""
        for key in ("sha256", "hash", "snapshot_sha256"):
            value = manifest.get(key)
            if isinstance(value, str) and len(value) == 64:
                return value
        return ""

    @staticmethod
    def _series_view(item: dict[str, Any]) -> SeriesView | None:
        series_id = str(item.get("id") or "")
        if not is_safe_id(series_id):
            return None
        points = [p for p in item.get("points") or [] if isinstance(p, dict)]
        observed = [
            p for p in points
            if p.get("status") in ("observed", "revised", "provisional")
            and p.get("value") is not None
        ]
        observed.sort(key=lambda p: str(p.get("date") or ""))
        latest = observed[-1] if observed else None
        previous = observed[-2] if len(observed) > 1 else None
        window = tuple(
            {
                "date": str(point.get("date")),
                "value": float(point.get("value")),
                "status": str(point.get("status") or "provisional"),
            }
            for point in observed
            if _as_float(point.get("value")) is not None
        )
        return SeriesView(
            id=series_id,
            label=clean_text(str(item.get("label") or series_id), 160),
            unit=clean_text(str(item.get("unit") or ""), 40),
            status=clean_text(str(item.get("status") or "unknown"), 24),
            native_frequency=clean_text(str(item.get("nativeFrequency") or ""), 24),
            source_ids=tuple(str(s) for s in item.get("sourceIds") or []),
            observations=len(observed),
            latest_date=str(latest.get("date")) if latest else None,
            latest_value=_as_float(latest.get("value")) if latest else None,
            previous_date=str(previous.get("date")) if previous else None,
            previous_value=_as_float(previous.get("value")) if previous else None,
            points=window,
        )

    # --- public view -----------------------------------------------------
    @property
    def generated_at(self) -> str:
        self.ensure_loaded()
        return self._generated_at

    @property
    def schema_version(self) -> str:
        self.ensure_loaded()
        return self._schema

    @property
    def digest(self) -> str:
        self.ensure_loaded()
        return self._hash

    @property
    def series_count(self) -> int:
        self.ensure_loaded()
        return len(self._series)

    def series(self, series_id: str) -> SeriesView | None:
        self.ensure_loaded()
        return self._series.get(series_id)

    def signal(self, signal_id: str) -> dict[str, Any] | None:
        self.ensure_loaded()
        return self._signals.get(signal_id)

    def yield_curve(self) -> dict[str, Any]:
        self.ensure_loaded()
        return self._yield_curve

    def all_series(self) -> list[SeriesView]:
        """Every published series, deterministic id order."""
        self.ensure_loaded()
        return [self._series[key] for key in sorted(self._series)]

    def series_window(self, series_id: str, limit: int = 48) -> list[dict[str, Any]]:
        view = self.series(series_id)
        return view.window(limit) if view is not None else []

    def all_signals(self) -> list[dict[str, Any]]:
        """Published signals in deterministic id order."""
        self.ensure_loaded()
        return [self._signals[key] for key in sorted(self._signals)]

    def search_series(self, text: str, limit: int = 8) -> list[SeriesView]:
        """Rank published series by lexical relevance to a question.

        The match is intentionally simple and auditable: aliases mapped to
        canonical ids, then token overlap with the label and id. A hit is a
        candidate for evidence, never proof that the series answers the
        question.
        """
        self.ensure_loaded()
        # Hyphenation is a formatting choice, not a distinction: search
        # "central-bank" and "central bank" the same way on both sides.
        lowered = re.sub(r"[-_]", " ", (text or "").lower())
        tokens = {
            token for token in re.findall(r"[a-z0-9.]+", lowered)
            if len(token) >= 3 and token not in _STOP_TOKENS
        }
        scored: list[tuple[float, str, SeriesView]] = []
        for alias, ids in SERIES_ALIASES.items():
            if re.sub(r"[-_]", " ", alias) in lowered:
                for series_id in ids:
                    view = self._series.get(series_id)
                    if view is not None:
                        scored.append((3.0, series_id, view))
        for view in self._series.values():
            label_tokens = set(re.findall(r"[a-z0-9.]+", view.label.lower()))
            overlap = len(tokens & (label_tokens | set(re.findall(r"[a-z0-9.]+", view.id.lower()))))
            if overlap:
                scored.append((0.6 * overlap, view.id, view))
        best: dict[str, tuple[float, SeriesView]] = {}
        for score, series_id, view in sorted(scored, key=lambda item: (-item[0], item[1])):
            if series_id not in best:
                best[series_id] = (score, view)
        return [view for _, view in sorted(best.values(), key=lambda item: (-item[0], item[1].id))[:limit]]

    def freshness(self, now: str | None = None) -> dict[str, Any]:
        """Snapshot-level freshness. Never confuses publication with observation.

        ``status`` describes OTRA's own refresh age. Individual observation dates
        are separate and are always reported alongside it.
        """
        self.ensure_loaded()
        generated = self._generated_at
        age_days: float | None = None
        status = "unknown"
        try:
            stamp = datetime.fromisoformat(generated.replace("Z", "+00:00"))
            reference = (
                datetime.fromisoformat(now.replace("Z", "+00:00"))
                if now
                else datetime.now(timezone.utc)
            )
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=timezone.utc)
            age_days = max(0.0, (reference - stamp).total_seconds() / 86400.0)
            status = "fresh" if age_days <= 2 else "delayed" if age_days <= 7 else "stale"
        except ValueError:
            pass
        return {
            "generated_at": generated,
            "age_days": round(age_days, 1) if age_days is not None else None,
            "status": status,
        }

    def series_freshness(self, series_id: str, now: str | None = None) -> dict[str, Any]:
        """Observation-date freshness against the series' own cadence."""
        view = self.series(series_id)
        if view is None:
            return {"available": False, "status": "unavailable"}
        lag_days: float | None = None
        if view.latest_date:
            try:
                observed = datetime.fromisoformat(view.latest_date + "T00:00:00+00:00")
                reference = (
                    datetime.fromisoformat(now.replace("Z", "+00:00"))
                    if now
                    else datetime.now(timezone.utc)
                )
                lag_days = max(0.0, (reference - observed).total_seconds() / 86400.0)
            except ValueError:
                lag_days = None
        tolerance = _FREQUENCY_TOLERANCE_DAYS.get(view.native_frequency, 550)
        if lag_days is None:
            status = "unavailable"
        elif lag_days <= tolerance:
            status = "current"
        elif lag_days <= tolerance * 2:
            status = "delayed"
        else:
            status = "historical"
        return {
            "available": True,
            "status": status,
            "latest_date": view.latest_date,
            "lag_days": round(lag_days, 1) if lag_days is not None else None,
            "tolerance_days": tolerance,
            "native_frequency": view.native_frequency,
        }

    # --- context building -------------------------------------------------
    def build_context(
        self,
        *,
        route: str,
        series_ids: list[str],
        explanation_id: str = "",
        section: str = "",
        audience: str = "student",
        subject: str = "",
        details: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        self.ensure_loaded()
        path = "/" + (route or "/").split("?", 1)[0].lstrip("/")
        chosen: list[SeriesView] = []
        signals: list[dict[str, Any]] = []
        curve: dict[str, Any] | None = None
        notes: list[str] = []

        def add(series_id: str) -> None:
            if not is_safe_id(series_id):
                return
            view = self._series.get(series_id)
            if view is not None and view not in chosen:
                chosen.append(view)

        for series_id in series_ids[:8]:
            add(series_id)

        economy = re.match(r"^/economies/([a-z0-9-]+)", path)
        if economy:
            slug = economy.group(1)
            prefixes = ECONOMY_PREFIXES.get(slug)
            if prefixes is None:
                notes.append("This economy route has no mapped published series.")
            else:
                for view in self._series.values():
                    if view.id.startswith(prefixes):
                        add(view.id)

        market = re.match(r"^/markets/([a-z0-9-]+)", path)
        if market:
            slug = market.group(1)
            mapped = MARKET_SERIES.get(slug)
            if mapped:
                for series_id in mapped:
                    add(series_id)
            elif slug != "":
                notes.append(
                    "This market has no published observation series; its displayed path is illustrative "
                    "and must not be described as live market data."
                )

        signal_match = re.match(r"^/signals/([a-z0-9-]+)", path)
        if signal_match:
            record = self._signals.get(signal_match.group(1))
            if record:
                signals.append(_signal_context(record))
                for series_id in record.get("series") or []:
                    add(str(series_id))
            else:
                notes.append("No signal with this identifier is published.")

        page_event = _event_context(path)
        page_story = _times_story(path)
        page_year = _times_year(path)
        page_times = _times_front(path)
        page_record = page_event or page_story or page_year or page_times

        if path.startswith("/labs") or "yield" in path:
            yc = self._yield_curve
            if yc.get("available"):
                curve = {
                    "as_of": yc.get("asOf"),
                    "classification": yc.get("classification"),
                    "tenors": yc.get("tenors"),
                    "spread_10y_2y": yc.get("spread10y2y"),
                    "spread_10y_3m": yc.get("spread10y3m"),
                    "source": yc.get("source"),
                }
            else:
                notes.append("The published yield curve is currently unavailable.")

        overview = False
        if not chosen and not signals and curve is None:
            if page_record:
                notes.append(
                    "The page_record below supplies this page's evidence. No generic snapshot "
                    "overview was added. Do not substitute current headline indicators for the "
                    "page's historical or story-specific record."
                )
            elif path.startswith("/markets/"):
                notes.append(
                    "No published series maps to this market section. Do not substitute unrelated "
                    "headline indicators; explain only what the page itself states."
                )
            else:
                for series_id in OVERVIEW_SERIES:
                    add(series_id)
                for signal_id in OVERVIEW_SIGNALS:
                    record = self._signals.get(signal_id)
                    if record:
                        signals.append(_signal_context(record))
                overview = bool(chosen or signals)
                if overview:
                    notes.append(
                        "This page does not map to one series. The series and signals above are "
                        "OTRA's published headline overview, not figures displayed on this page. "
                        "Describe them as the dated published snapshot and never as live data."
                    )
                else:
                    notes.append(
                        "No numerical series are supplied for this section. Explain the concept without "
                        "stating any specific value, date or data source."
                    )

        clean_details = {
            clean_text(str(key), 40): clean_text(str(value), 160)
            for key, value in list((details or {}).items())[:12]
        }
        if page_record:
            notes.append(
                "The page_record below is OTRA's own dated record for the page being viewed. "
                "Use it directly; do not describe it as live data or as a search result."
            )
        if clean_details:
            notes.append(
                "client_labels are display labels supplied by the page. They are not measurements; "
                "only series, signals, page_record and yield_curve contain evidence."
            )

        return {
            "route": path,
            "explanation_id": clean_text(explanation_id, 120),
            "section": clean_text(section, 160),
            "subject": clean_text(subject, 160),
            "client_labels": clean_details,
            "audience": audience,
            "snapshot": {
                "generated_at": self._generated_at,
                "schema_version": self._schema,
                "series_count": len(self._series),
            },
            "series": [view.as_context() for view in chosen],
            "signals": signals,
            "yield_curve": curve,
            "page_record": page_record,
            "scope": "overview" if overview else "page",
            "notes": notes,
        }

    def context_digest(self, context: dict[str, Any]) -> str:
        payload = json.dumps(context, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return hashlib.sha256(payload).hexdigest()[:16]


def _clip(value: Any, limit: int = 900) -> str:
    return clean_text(str(value or ""), limit)


def _read_json(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _event_context(path: str) -> dict[str, Any] | None:
    match = re.match(r"^/(?:history|times/archive/event)/([a-z0-9-]+)", path)
    if not match:
        return None
    event_id = match.group(1)
    for event in _read_json(HISTORY_CONFIG).get("events") or []:
        if not isinstance(event, dict) or str(event.get("id")) != event_id:
            continue
        timeline = [
            {"date": _clip(item.get("date"), 24), "event": _clip(item.get("event"), 240)}
            for item in (event.get("timeline") or [])[:12]
            if isinstance(item, dict)
        ]
        return {
            "kind": "historical_event",
            "id": event_id,
            "title": _clip(event.get("title"), 200),
            "start": _clip(event.get("start"), 24),
            "end": _clip(event.get("end"), 24),
            "region": _clip(event.get("region"), 40),
            "type": _clip(event.get("type"), 40),
            "severity": _clip(event.get("severity"), 30),
            "health_crisis": bool(event.get("healthCrisis")),
            "summary": _clip(event.get("summary"), 700),
            "background": _clip(event.get("background"), 1000),
            "timeline": timeline,
            "market_reaction": _clip(event.get("marketReaction"), 800),
            "economic_impact": _clip(event.get("economicImpact"), 1000),
            "policy_response": _clip(event.get("policyResponse"), 800),
            "aftermath": _clip(event.get("aftermath"), 800),
            "sources": [
                {"name": _clip(source.get("name"), 120), "url": _clip(source.get("url"), 300)}
                for source in (event.get("sources") or [])[:6]
                if isinstance(source, dict)
            ],
            "related_series": [str(item) for item in event.get("relatedSeries") or []][:8],
            "note": "Modern retrospective reconstruction, not reporting published in that year.",
        }
    return None


def _times_story(path: str) -> dict[str, Any] | None:
    match = re.match(r"^/times/story/([a-z0-9-]+)", path)
    if not match:
        return None
    slug = match.group(1)
    latest = _read_json(TIMES_LATEST)
    for story in latest.get("stories") or []:
        if not isinstance(story, dict) or str(story.get("slug")) != slug:
            continue
        chart = story.get("chart") if isinstance(story.get("chart"), dict) else None
        return {
            "kind": "times_story",
            "headline": _clip(story.get("headline"), 240),
            "deck": _clip(story.get("deck"), 500),
            "section": _clip(story.get("sectionTitle"), 100),
            "kind_label": _clip(story.get("kind"), 20),
            "published_at": _clip(story.get("publishedAt"), 40),
            "paragraphs": [_clip(item, 900) for item in (story.get("paragraphs") or [])[:3]],
            "what_happened": _clip(story.get("whatHappened"), 1200),
            "why_it_matters": _clip(story.get("whyItMatters"), 900),
            "context": _clip(story.get("context"), 900),
            "data_points": [
                {
                    "label": _clip(item.get("label"), 120),
                    "value": item.get("value"),
                    "unit": _clip(item.get("unit"), 30),
                    "date": _clip(item.get("date"), 24),
                    "source": _clip(item.get("source"), 120),
                }
                for item in (story.get("dataPoints") or [])[:8]
                if isinstance(item, dict)
            ],
            "chart": (
                {
                    "title": _clip(chart.get("title"), 200),
                    "unit": _clip(chart.get("unit"), 30),
                    "source": _clip(chart.get("source"), 120),
                    "latest_date": _clip(chart.get("latestDate"), 24),
                    "points": (chart.get("points") or [])[-12:],
                }
                if chart
                else None
            ),
            "sources": [
                {
                    "name": _clip(source.get("name"), 120),
                    "title": _clip(source.get("title"), 240),
                    "url": _clip(source.get("url"), 300),
                    "published_at": _clip(source.get("publishedAt"), 40),
                    "official": bool(source.get("official")),
                }
                for source in (story.get("sources") or [])[:6]
                if isinstance(source, dict)
            ],
            "note": "Automated current-world report assembled from named publisher metadata; not original OTRA reporting.",
        }
    return None


def _times_year(path: str) -> dict[str, Any] | None:
    match = re.match(r"^/times/archive/(\d{4})$", path)
    if not match:
        return None
    year = int(match.group(1))
    archive = _read_json(TIMES_HISTORY)
    for record in archive.get("years") or []:
        if not isinstance(record, dict) or record.get("year") != year:
            continue
        return {
            "kind": "archive_year",
            "year": year,
            "coverage": _clip(record.get("coverage"), 30),
            "headline": _clip(record.get("headline"), 240),
            "overview": _clip(record.get("overview"), 1400),
            "sections": [
                {
                    "title": _clip(section.get("title"), 120),
                    "paragraphs": [_clip(item, 900) for item in (section.get("paragraphs") or [])[:4]],
                }
                for section in (record.get("sections") or [])[:10]
                if isinstance(section, dict)
            ],
            "indicators": (record.get("indicators") or [])[:10],
            "events": record.get("events") or [],
            "note": "Retrospective reconstruction from dated observations and curated dossiers.",
        }
    return None


def _times_front(path: str) -> dict[str, Any] | None:
    if path not in ("/times", "/times/current") and not re.match(
        r"^/times/edition/[A-Za-z0-9._-]+$", path
    ):
        return None
    latest = _read_json(TIMES_LATEST)
    if not latest:
        return None
    return {
        "kind": "times_edition",
        "id": _clip(latest.get("id"), 60),
        "coverage_date": _clip(latest.get("coverageDate"), 24),
        "published_at": _clip(latest.get("publishedAt"), 40),
        "stats": latest.get("stats") or {},
        "editor_briefing": _clip(latest.get("editorBriefing"), 1600),
        "top_stories": [
            {
                "headline": _clip(story.get("headline"), 240),
                "section": _clip(story.get("sectionTitle"), 100),
                "deck": _clip(story.get("deck"), 300),
            }
            for story in (latest.get("stories") or [])[:10]
            if isinstance(story, dict)
        ],
        "note": "Current-world automated edition, separate from the historical archive.",
    }


def _signal_context(record: dict[str, Any]) -> dict[str, Any]:
    keys = (
        "id",
        "name",
        "status",
        "available",
        "value",
        "unit",
        "observedAt",
        "direction",
        "duration",
        "threshold",
        "operator",
        "strength",
        "percentile",
        "caveat",
        "sources",
        "series",
    )
    return {key: record.get(key) for key in keys if key in record}


def _as_float(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)
