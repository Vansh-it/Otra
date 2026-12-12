"""URL normalisation and story clustering.

Two publishers reporting the same event must become one story with two sources.
The clustering is deliberately conservative:

* identical canonical URLs always merge;
* otherwise a candidate must be published within 72 hours, share meaningful
  title tokens, and have a high token-overlap or sequence similarity.

It never merges on a shared entity alone (many different stories mention the
Federal Reserve), and it keeps every source attached to the merged story so a
repeated wire copy cannot inflate the ranking as if it were independent
reporting.
"""

from __future__ import annotations

import difflib
import hashlib
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from .classify import Classification
from .feed import FeedItem

_TRACKING_PREFIXES = ("utm_", "pk_", "mtm_", "hsa_")
_TRACKING_PARAMS = {
    "fbclid", "gclid", "dclid", "msclkid", "yclid", "igshid", "mc_cid", "mc_eid",
    "ref", "referrer", "source", "campaign", "cmpid", "smid", "oc", "s_kwcid",
}
_PUNCT = re.compile(r"[^\w\s]")
_SPACE = re.compile(r"\s+")
_SOURCE_SUFFIX = re.compile(r"\s+[-|–—]\s+[^-|–—]{2,40}$")

STOPWORDS = frozenset(
    """
    a an and are as at be been but by for from had has have he her his how in into is it its
    of on or our out over said says she that the their them there these they this to was were
    what when where which who will with would you your about after before more than new
    """.split()
)


def canonical_url(url: str) -> str:
    """Strip fragments and tracking parameters; keep meaningful query params."""
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return url.strip()
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return ""
    host = parts.hostname.lower()
    if host.startswith("www."):
        host = host[4:]
    if parts.port and parts.port not in (80, 443):
        host = f"{host}:{parts.port}"
    path = re.sub(r"/+", "/", parts.path or "/")
    if path != "/":
        path = path.rstrip("/")
    kept: list[tuple[str, str]] = []
    for key, value in parse_qsl(parts.query, keep_blank_values=False):
        lowered = key.lower()
        if lowered in _TRACKING_PARAMS or lowered.startswith(_TRACKING_PREFIXES):
            continue
        kept.append((key, value))
    return urlunsplit(("https", host, path, urlencode(sorted(kept)), ""))


def normalise_title(title: str) -> str:
    text = _SOURCE_SUFFIX.sub("", title or "").lower()
    text = _PUNCT.sub(" ", text)
    return _SPACE.sub(" ", text).strip()


def title_tokens(title: str) -> set[str]:
    return {
        token
        for token in normalise_title(title).split()
        if len(token) >= 3 and token not in STOPWORDS and not token.isdigit()
    }


def story_key(title: str, url: str) -> str:
    material = f"{url}|{normalise_title(title)}".encode("utf-8")
    return hashlib.sha256(material).hexdigest()[:16]


@dataclass
class RawItem:
    item: FeedItem
    classification: Classification
    canonical_url: str
    tokens: set[str]


@dataclass
class StoryCluster:
    id: str
    items: list[RawItem] = field(default_factory=list)
    first_published: datetime | None = None
    last_published: datetime | None = None

    @property
    def lead(self) -> RawItem:
        # The earliest authoritative report is the lead; recency alone must not
        # let a late rewrite become the canonical account.
        return sorted(
            self.items,
            key=lambda raw: (
                raw.item.tier,
                raw.item.published_at,
                raw.item.source_id,
            ),
        )[0]

    @property
    def official(self) -> bool:
        return any(raw.item.official for raw in self.items)

    @property
    def source_ids(self) -> list[str]:
        return sorted({raw.item.source_id for raw in self.items})

    @property
    def domains(self) -> list[str]:
        hosts = set()
        for raw in self.items:
            try:
                hosts.add(urlsplit(raw.canonical_url).hostname or raw.item.source_id)
            except ValueError:
                hosts.add(raw.item.source_id)
        return sorted(hosts)

    def add(self, raw: RawItem) -> None:
        self.items.append(raw)
        if self.first_published is None or raw.item.published_at < self.first_published:
            self.first_published = raw.item.published_at
        if self.last_published is None or raw.item.published_at > self.last_published:
            self.last_published = raw.item.published_at


def _similar(a: RawItem, b: RawItem) -> bool:
    if a.canonical_url and a.canonical_url == b.canonical_url:
        return True
    if not a.tokens or not b.tokens:
        return False
    overlap = len(a.tokens & b.tokens)
    if overlap < 2 and not (overlap == 1 and len(a.tokens) <= 4 and len(b.tokens) <= 4):
        return False
    union = len(a.tokens | b.tokens)
    jaccard = overlap / union if union else 0.0
    ratio = difflib.SequenceMatcher(
        None, " ".join(sorted(a.tokens)), " ".join(sorted(b.tokens))
    ).ratio()
    # Different sections may still describe the same event, but a shared topic
    # plus strong lexical overlap is required.
    return jaccard >= 0.45 or ratio >= 0.78


def cluster_items(items: list[RawItem], *, window_hours: int = 72) -> list[StoryCluster]:
    """Group near-identical reports, preserving every source.

    Cluster ids are stable integers from a monotonic counter, so merging two
    clusters never invalidates ids held by the token index.
    """
    window = timedelta(hours=window_hours)
    clusters: dict[int, StoryCluster] = {}
    index: dict[str, set[int]] = {}
    seen_urls: dict[str, int] = {}
    counter = 0

    def candidate_ids(raw: RawItem) -> set[int]:
        ids: set[int] = set()
        if raw.canonical_url and raw.canonical_url in seen_urls:
            ids.add(seen_urls[raw.canonical_url])
        for token in sorted(raw.tokens, key=len, reverse=True)[:8]:
            ids |= index.get(token, set())
        return ids

    for raw in sorted(items, key=lambda r: r.item.published_at):
        matches: list[int] = []
        for cid in candidate_ids(raw):
            cluster = clusters.get(cid)
            if cluster is None:
                continue
            if cluster.last_published and raw.item.published_at - cluster.last_published > window:
                continue
            if any(_similar(raw, existing) for existing in cluster.items):
                matches.append(cid)
            if len(matches) >= 2:
                break

        if matches:
            target_id = matches[0]
            target = clusters[target_id]
            target.add(raw)
            # Merge any additional matching cluster into the target and rebuild
            # the token index, because those clusters no longer exist.
            if len(matches) > 1:
                for cid in sorted(set(matches[1:])):
                    other = clusters.pop(cid, None)
                    if other is None:
                        continue
                    for existing in other.items:
                        target.add(existing)
                index.clear()
                for cid, cluster in clusters.items():
                    for token in {t for item in cluster.items for t in item.tokens}:
                        index.setdefault(token, set()).add(cid)
        else:
            target_id = counter
            counter += 1
            cluster = StoryCluster(id=story_key(raw.item.title, raw.canonical_url))
            cluster.add(raw)
            clusters[target_id] = cluster

        if raw.canonical_url:
            seen_urls[raw.canonical_url] = target_id
        for token in raw.tokens:
            index.setdefault(token, set()).add(target_id)

    # Deterministic order: newest cluster first, then id.
    return sorted(
        clusters.values(),
        key=lambda c: (
            -(c.last_published.timestamp() if c.last_published else 0.0),
            c.id,
        ),
    )
