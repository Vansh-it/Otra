"""SHA-256 integrity hashing for stored datasets and published snapshots."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Iterable

CHUNK = 1 << 20
MANIFEST_NAME = "manifest.json"


def checksum_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def checksum_text(payload: str) -> str:
    return checksum_bytes(payload.encode("utf-8"))


def checksum_file(path: Path | str) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        while True:
            chunk = handle.read(CHUNK)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def checksum_json(payload: Any) -> str:
    """Stable checksum: canonical JSON serialization (sorted keys, no whitespace variance)."""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return checksum_text(canonical)


def write_manifest(directory: Path, files: Iterable[str], meta: dict[str, Any]) -> Path:
    """Write ``manifest.json`` describing checksums of every published file.

    Written last so a partially written publication cannot appear complete.
    """
    entries = {}
    for name in sorted(set(files)):
        target = directory / name
        if target.is_file():
            entries[name] = checksum_file(target)
    manifest = {
        "algorithm": "sha256",
        "files": entries,
        "meta": meta,
    }
    target = directory / MANIFEST_NAME
    tmp = target.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8")
    tmp.replace(target)
    return target


def verify_manifest(directory: Path) -> tuple[bool, list[str]]:
    """Re-hash published files and compare with the manifest.

    Returns ``(ok, problems)``. A missing manifest is reported as a problem rather
    than silently passing.
    """
    target = directory / MANIFEST_NAME
    if not target.is_file():
        return False, [f"{MANIFEST_NAME} missing in {directory}"]
    try:
        manifest = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return False, [f"manifest unreadable: {exc}"]

    if manifest.get("algorithm") != "sha256":
        return False, [f"unsupported algorithm: {manifest.get('algorithm')!r}"]

    problems: list[str] = []
    declared = manifest.get("files", {})
    for name, expected in declared.items():
        path = directory / name
        if not path.is_file():
            problems.append(f"missing file: {name}")
            continue
        actual = checksum_file(path)
        if actual != expected:
            problems.append(f"checksum mismatch: {name}")

    for path in directory.rglob("*"):
        if path.is_file() and path.name != MANIFEST_NAME:
            rel = path.relative_to(directory).as_posix()
            if rel not in declared:
                problems.append(f"undeclared file: {rel}")

    return (not problems), problems
