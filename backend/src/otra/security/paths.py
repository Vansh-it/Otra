"""Filesystem path confinement.

All pipeline reads and writes must resolve inside an explicitly declared root
directory. User-influenced path segments are rejected rather than sanitized after
the fact.
"""

from __future__ import annotations

from pathlib import Path, PurePosixPath, PureWindowsPath

_FORBIDDEN = ("\x00", "\n", "\r")


class PathViolation(ValueError):
    """Raised when a requested path escapes its allowed root or is malformed."""


def _is_within(child: Path, root: Path) -> bool:
    try:
        child.relative_to(root)
    except ValueError:
        return False
    return True


def safe_join(root: Path | str, *parts: str) -> Path:
    """Join ``parts`` onto ``root`` and guarantee the result stays inside ``root``.

    Rejects absolute segments, drive letters, parent traversal and control
    characters.
    """
    root_path = Path(root).resolve()

    for part in parts:
        if not isinstance(part, str):
            raise PathViolation("path segments must be strings")
        if not part or part in (".", ".."):
            raise PathViolation(f"invalid path segment: {part!r}")
        for char in _FORBIDDEN:
            if char in part:
                raise PathViolation("control characters are not allowed in paths")
        # Reject absolute/drive-bearing segments in either POSIX or Windows form.
        if part.startswith(("/", "\\")) or (":" in part[:3]):
            raise PathViolation(f"absolute path segment rejected: {part!r}")
        # Parent traversal is rejected outright, including percent-encoded forms
        # that would traverse if anything later decoded the segment.
        lowered = part.lower()
        if ".." in part or "%2e" in lowered or "%2f" in lowered or "%5c" in lowered:
            raise PathViolation(f"parent traversal rejected: {part!r}")
        posix = PurePosixPath(part)
        windows = PureWindowsPath(part)
        if ".." in posix.parts or ".." in windows.parts:
            raise PathViolation(f"parent traversal rejected: {part!r}")

    candidate = root_path.joinpath(*parts).resolve()
    if not _is_within(candidate, root_path):
        raise PathViolation("resolved path escapes the allowed directory")
    if candidate == root_path:
        raise PathViolation("refusing to operate on the root directory itself")
    return candidate


def ensure_within(root: Path | str, target: Path | str) -> Path:
    """Resolve ``target`` and assert it lies inside ``root``."""
    root_path = Path(root).resolve()
    resolved = Path(target).resolve()
    if not _is_within(resolved, root_path):
        raise PathViolation(f"path {target!s} is outside {root_path}")
    return resolved
