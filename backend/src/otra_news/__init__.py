"""OTRA Times news intelligence.

The package turns permitted RSS feeds into a validated, deduplicated and
ranked editorial edition. It is deliberately separate from the financial data
pipeline so a news-provider outage can never destroy the last good newspaper
or abort the financial refresh.

Public entry points:

* :func:`otra_news.editorial.build_edition` — deterministic edition builder.
* :func:`otra_news.store.publish_edition` — immutable edition publication.
* :func:`otra_news.history.build_history_archive` — year-wise archive.
"""

__all__ = ["editorial", "history", "store"]
