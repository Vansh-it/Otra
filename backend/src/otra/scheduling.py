"""Cross-platform advisory file lock for scheduled runs.

A scheduled pipeline run must never overlap itself: two concurrent runs would
fetch the same providers twice, race on the same DuckDB files and write a
half-updated snapshot. This lock makes "one run at a time" an enforced
invariant rather than a convention that depends on a correctly-configured
cron/systemd timer.

Design:

* **Non-blocking.** Acquiring a held lock raises :class:`LockHeld` immediately
  instead of waiting. A scheduler that fires while a previous run is still going
  should skip, not pile up behind it - blocking would let a slow provider build
  an unbounded queue of pending runs.
* **Cross-platform.** Windows has no ``fcntl``, so ``msvcrt.locking`` is used
  there and ``fcntl.flock`` on POSIX. Both are advisory OS-level locks on the
  same lock file.
* **Self-healing.** The lock is bound to the file descriptor, not the path, so
  it is released automatically when the process exits - a crashed run cannot
  leave a stale lock that blocks the next one forever.
* **Explicit release.** As a context manager it releases on exit however the
  block completes; the lock file itself is removed on release so ``ps``/``ls``
  does not accumulate dead files.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from types import TracebackType

__all__ = ["LockHeld", "FileLock"]


class LockHeld(RuntimeError):
    """Raised when a lock is already held by another live run."""


class FileLock:
    """An advisory, exclusive, non-blocking lock backed by a file.

    Args:
        path: Filesystem path of the lock file. Parent directories are created.
    """

    def __init__(self, path: Path | str) -> None:
        self._path = Path(path)
        self._fd: int | None = None

    @property
    def path(self) -> Path:
        return self._path

    @property
    def held(self) -> bool:
        return self._fd is not None

    def acquire(self) -> "FileLock":
        """Acquire the lock or raise :class:`LockHeld`. Returns self."""
        if self._fd is not None:
            raise LockHeld(f"lock already held by this instance: {self._path}")

        self._path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(str(self._path), os.O_RDWR | os.O_CREAT, 0o644)
        try:
            self._lock_fd(fd)
        except OSError:
            os.close(fd)
            raise LockHeld(f"another run holds the lock: {self._path}") from None

        # Record the owner pid for observability (not for correctness - the OS
        # lock is what actually excludes concurrent runs).
        try:
            os.ftruncate(fd, 0)
            os.write(fd, f"{os.getpid()}\n".encode("ascii"))
        except OSError:
            pass

        self._fd = fd
        return self

    def release(self) -> None:
        """Release the lock and remove the lock file. Safe to call twice."""
        fd = self._fd
        self._fd = None
        if fd is None:
            return
        try:
            self._unlock_fd(fd)
        finally:
            os.close(fd)
            try:
                self._path.unlink()
            except OSError:
                # The lock is already released; a failed unlink is cosmetic.
                pass

    # -- platform-specific primitives ---------------------------------

    def _lock_fd(self, fd: int) -> None:
        if sys.platform == "win32":
            import msvcrt

            # LOCK_NB makes this non-blocking; a held lock raises EACCES/EDEADLK.
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def _unlock_fd(self, fd: int) -> None:
        if sys.platform == "win32":
            import msvcrt

            try:
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            except OSError:
                pass
        else:
            import fcntl

            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            except OSError:
                pass

    def __enter__(self) -> "FileLock":
        return self.acquire()

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.release()
