"""Command line for OTRA Times.

    python -m otra_news refresh         # fetch, cluster, build and publish
    python -m otra_news status          # last attempt + last good edition
    python -m otra_news validate        # re-validate the published latest edition
    python -m otra_news history         # rebuild the year-wise archive
    python -m otra_news report          # JSON counts for the final audit

No command prints a credential. A refresh failure exits non-zero but never
deletes or rewrites the previous edition.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Sequence

from otra.config import get_settings
from otra.logging_setup import configure_logging
from otra_ai.snapshot import SnapshotView

from .app import create_app
from .daemon import run_daemon
from .editorial import edition_word_count, validate_edition
from .history import build_history_archive
from .images import ImageService, enrich_latest_images, set_override
from .refresh import news_status, refresh_edition
from .store import publish_history, read_latest

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_USAGE = 2


def default_root() -> Path:
    return Path(__file__).resolve().parents[2] / "snapshots" / "times"


def _print(payload: object) -> None:
    print(json.dumps(payload, indent=2, ensure_ascii=False))


def cmd_refresh(args: argparse.Namespace) -> int:
    configure_logging(get_settings().otra_log_dir, level="INFO")
    report = refresh_edition(
        root=Path(args.root),
        min_words=args.min_words,
        now=None,
    )
    _print(report.as_dict())
    return EXIT_OK if report.ok else EXIT_FAILED


def cmd_status(args: argparse.Namespace) -> int:
    _print(news_status(Path(args.root)))
    return EXIT_OK


def cmd_validate(args: argparse.Namespace) -> int:
    root = Path(args.root)
    edition = read_latest(root)
    if edition is None:
        print("no published edition", file=sys.stderr)
        return EXIT_FAILED
    problems = validate_edition(edition, min_words=args.min_words)
    _print(
        {
            "ok": not problems,
            "id": edition.get("id"),
            "stories": len(edition.get("stories") or []),
            "words": edition_word_count(edition),
            "problems": problems,
        }
    )
    return EXIT_OK if not problems else EXIT_FAILED


def cmd_history(args: argparse.Namespace) -> int:
    snapshot = SnapshotView()
    archive = build_history_archive(snapshot, through=args.through)
    if not args.no_images:
        try:
            ImageService(root=Path(args.root)).enrich_history(archive)
        except Exception as exc:  # noqa: BLE001 - archive publication must survive a provider outage
            print(f"history images unavailable: {type(exc).__name__}", file=sys.stderr)
    path = publish_history(Path(args.root), archive)
    _print(
        {
            "ok": True,
            "path": str(path),
            "years": len(archive["years"]),
            "events": len(archive["events"]),
            "firstYear": archive["coverage"]["firstYear"],
            "lastYear": archive["coverage"]["lastYear"],
            "earliestAnnualData": archive["coverage"]["earliestAnnualData"],
            "earliestCuratedEvent": archive["coverage"]["earliestCuratedEvent"],
            "images": archive.get("coverage", {}).get("images", {}).get("selected", 0),
        }
    )
    return EXIT_OK


def cmd_images(args: argparse.Namespace) -> int:
    _print(enrich_latest_images(Path(args.root), limit=args.limit))
    return EXIT_OK


def cmd_image_override(args: argparse.Namespace) -> int:
    candidate = None
    if args.candidate:
        candidate = json.loads(Path(args.candidate).read_text(encoding="utf-8"))
    set_override(args.key, args.action, candidate=candidate, note=args.note or "")
    _print({"ok": True, "key": args.key, "action": args.action})
    return EXIT_OK


def cmd_serve(args: argparse.Namespace) -> int:
    import uvicorn

    configure_logging(get_settings().otra_log_dir, level="INFO")
    uvicorn.run(create_app(Path(args.root)), host=args.host, port=args.port, log_level="info")
    return EXIT_OK


def cmd_daemon(args: argparse.Namespace) -> int:
    configure_logging(get_settings().otra_log_dir, level="INFO")
    return run_daemon(
        Path(args.root),
        interval_seconds=args.interval,
        min_words=args.min_words,
        once=args.once,
    )


def cmd_report(args: argparse.Namespace) -> int:
    root = Path(args.root)
    edition = read_latest(root)
    if edition is None:
        _print({"published": False, "status": news_status(root)})
        return EXIT_FAILED
    sections: dict[str, int] = {}
    for story in edition.get("stories") or []:
        section = str(story.get("section"))
        sections[section] = sections.get(section, 0) + 1
    _print(
        {
            "published": True,
            "id": edition.get("id"),
            "coverageDate": edition.get("coverageDate"),
            "publishedAt": edition.get("publishedAt"),
            "stories": len(edition.get("stories") or []),
            "words": edition_word_count(edition),
            "sections": sections,
            "sources": len(
                {
                    source.get("url")
                    for story in edition.get("stories") or []
                    for source in story.get("sources") or []
                }
            ),
            "charts": sum(1 for story in edition.get("stories") or [] if story.get("chart")),
            "images": sum(1 for story in edition.get("stories") or [] if story.get("image")),
            "imageProvider": (edition.get("provenance") or {}).get("images", {}).get("provider"),
            "feeds": len((edition.get("provenance") or {}).get("feeds") or []),
            "status": news_status(root),
        }
    )
    return EXIT_OK


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="otra-news", description="OTRA Times news pipeline")
    parser.add_argument("--root", default=str(default_root()), help="published Times directory")
    sub = parser.add_subparsers(dest="command", required=True)

    p_refresh = sub.add_parser("refresh", help="fetch, build and publish a new edition")
    p_refresh.add_argument("--min-words", type=int, default=1200)

    sub.add_parser("status", help="last attempt and last good edition")

    p_validate = sub.add_parser("validate", help="validate the latest published edition")
    p_validate.add_argument("--min-words", type=int, default=1200)

    p_history = sub.add_parser("history", help="rebuild the year-wise archive")
    p_history.add_argument("--through", type=int, default=None)
    p_history.add_argument("--no-images", action="store_true", help="skip Wikimedia enrichment")

    p_images = sub.add_parser("images", help="enrich the current edition with Commons metadata")
    p_images.add_argument("--limit", type=int, default=None)

    p_override = sub.add_parser("image-override", help="set an editorial image override")
    p_override.add_argument("--key", required=True)
    p_override.add_argument("--action", required=True, choices=("auto", "remove", "illustrative", "select"))
    p_override.add_argument("--candidate", help="JSON candidate file for --action select")
    p_override.add_argument("--note", default="")

    p_serve = sub.add_parser("serve", help="serve the live edition JSON API")
    p_serve.add_argument("--host", default="127.0.0.1")
    p_serve.add_argument("--port", type=int, default=8788)

    p_daemon = sub.add_parser("daemon", help="refresh the edition on a fixed interval")
    p_daemon.add_argument("--interval", type=int, default=900, help="seconds between cycles")
    p_daemon.add_argument("--min-words", type=int, default=1200)
    p_daemon.add_argument("--once", action="store_true", help="run one cycle and exit")

    sub.add_parser("report", help="counts for the final audit")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    handlers = {
        "refresh": cmd_refresh,
        "status": cmd_status,
        "validate": cmd_validate,
        "history": cmd_history,
        "images": cmd_images,
        "image-override": cmd_image_override,
        "serve": cmd_serve,
        "daemon": cmd_daemon,
        "report": cmd_report,
    }
    return handlers[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
