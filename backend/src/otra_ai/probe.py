"""Verify configured provider models against the live catalogs.

The AI Brain skips a provider slot until it has a key and a model id, but a
model id can still be wrong or not entitled to the account. This developer
utility answers two questions without reading any credential back out:

1. does the configured model id appear in the provider's own model listing?
2. (``--live``) does a minimal completion against that model succeed?

Usage::

    cd backend && python -m otra_ai.probe
    cd backend && python -m otra_ai.probe --live --json

No credential is printed, logged or included in the returned structure.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from typing import Any

import httpx

from .providers import ProviderSpec, build_providers
from .settings import AISettings

CATALOG_TIMEOUT = httpx.Timeout(20.0, connect=8.0)
_LIVE_KINDS = {
    401: "auth",
    403: "auth",
    404: "unsupported",
    429: "rate_limit",
}


async def _catalog(
    client: httpx.AsyncClient, spec: ProviderSpec
) -> list[str] | None:
    """Return the provider's model ids, or None when the listing failed."""
    try:
        response = await client.get(
            spec.base_url.rstrip("/") + "/models",
            headers={
                "Authorization": f"Bearer {spec.api_key}",
                "Accept": "application/json",
            },
        )
    except httpx.HTTPError:
        return None
    if response.status_code >= 400:
        return None
    try:
        payload = response.json()
    except ValueError:
        return None
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, list):
        return None
    return [str(item["id"]) for item in data if isinstance(item, dict) and item.get("id")]


async def _live_check(client: httpx.AsyncClient, spec: ProviderSpec) -> str:
    """One minimal completion. Returns a safe classification, never prose."""
    payload: dict[str, Any] = {
        "model": spec.model,
        "messages": [{"role": "user", "content": "Reply with OK."}],
        "max_tokens": 16,
        "temperature": 0,
        "stream": False,
    }
    try:
        response = await client.post(
            spec.url,
            json=payload,
            headers={
                "Authorization": f"Bearer {spec.api_key}",
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
            timeout=spec.timeout_seconds,
        )
    except httpx.TimeoutException:
        return "timeout"
    except httpx.HTTPError:
        return "network"
    if response.status_code < 400:
        return "ok"
    return _LIVE_KINDS.get(response.status_code, "error")


async def probe(
    settings: AISettings | None = None,
    *,
    live: bool = False,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    settings = settings or AISettings()
    providers = build_providers(settings)
    catalogs: dict[str, list[str] | None] = {}
    rows: list[dict[str, Any]] = []

    async with httpx.AsyncClient(transport=transport, timeout=CATALOG_TIMEOUT) as client:
        for key, spec in providers.items():
            if spec.base_url not in catalogs:
                catalogs[spec.base_url] = await _catalog(client, spec)
            listed = catalogs[spec.base_url]
            if listed is None:
                catalog = "unknown"
            elif spec.model in listed:
                catalog = "listed"
            else:
                catalog = "missing"

            live_result = "skipped"
            if live and catalog != "missing":
                live_result = await _live_check(client, spec)

            rows.append(
                {
                    "slot": key,
                    "model": spec.model,
                    "base_url": spec.base_url,
                    "catalog": catalog,
                    "live": live_result,
                    "usable": catalog != "missing"
                    and (live_result in ("skipped", "ok")),
                }
            )

    return {
        "configured": len(rows),
        "live_checked": live,
        "providers": rows,
        "usable": [row["slot"] for row in rows if row["usable"]],
    }


def _render(result: dict[str, Any]) -> str:
    if not result["configured"]:
        return (
            "No provider is configured. Set NVIDIA_API_KEY (shared by every NVIDIA "
            "slot) or per-slot NVIDIA_API_KEY_* values in backend/.env."
        )
    lines = ["slot             catalog   live      model", "-" * 78]
    for row in result["providers"]:
        lines.append(
            f"{row['slot']:<16} {row['catalog']:<9} {row['live']:<9} {row['model']}"
        )
    lines.append("")
    lines.append(
        "usable: " + (", ".join(result["usable"]) if result["usable"] else "none")
    )
    if not result["live_checked"]:
        lines.append("catalog-only run; add --live to send one minimal completion per model.")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify OTRA provider models.")
    parser.add_argument("--live", action="store_true", help="send one minimal completion")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    args = parser.parse_args(argv)

    result = asyncio.run(probe(live=args.live))
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(_render(result))

    if not result["configured"]:
        return 2
    if not result["usable"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
