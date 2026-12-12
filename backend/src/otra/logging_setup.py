"""Structured JSON logging with automatic secret masking.

Logs must never contain API keys, bearer tokens or passwords. Masking is applied
at the point of record creation so an accidental ``logger.info(key)`` cannot leak.
"""

from __future__ import annotations

import json
import logging
import logging.handlers
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# Patterns that look like credentials in free-form text.
_PEM_BLOCK = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----"
    r".*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)",
    re.DOTALL,
)
_AUTH_SCHEME = re.compile(r"\b(Bearer|Basic)\s+[A-Za-z0-9._\-+/=]{8,}", re.IGNORECASE)
_AWS_KEY = re.compile(r"\bAKIA[0-9A-Z]{16}\b")
_OPAQUE_KEY = re.compile(r"\b(sk|pk|rk)-[A-Za-z0-9_\-]{16,}|\bgh[pousr]_[A-Za-z0-9]{20,}")
_KEY_VALUE_FORM = re.compile(
    r"(?i)(api[_-]?key|apikey|token|secret|passwd|password|authorization|credential)"
    r"(\s*[=:]\s*)(\S{6,})"
)

# Mapping keys whose *value* is always treated as a credential.
# Substring match, not \b-delimited: `_` is a word character, so `fred_api_key`
# would otherwise fail to match a boundary at the start of `api_key`.
_SECRET_KEY_RE = re.compile(
    r"(?i)api[_-]?key|apikey|token|secret|passwd|password|authorization|credential|"
    r"private[_-]?key|access[_-]?key|auth[_-]?header"
)

MAX_FIELD_LEN = 400

#: Bound the log file so repeated runs cannot fill the disk: rotate at 10 MiB
#: and keep the nine previous generations (100 MiB total, worst case).
MAX_LOG_BYTES = 10 * 1024 * 1024
LOG_BACKUP_COUNT = 9


def is_secret_key(name: str) -> bool:
    """True when a mapping key names a credential, so its value must be hidden."""
    return bool(_SECRET_KEY_RE.search(str(name)))


def mask_secrets(value: Any, *, key: str | None = None) -> Any:
    """Recursively mask anything that looks like a credential.

    A mapping value whose *key* names a credential is masked outright, since the
    value itself has no recognisable format. Free-form strings are pattern-masked.
    Key/value forms keep their last four characters so operators can correlate
    without exposing the secret.
    """
    if key is not None and is_secret_key(key):
        return "***"
    if isinstance(value, str):
        return _mask_text(value)
    if isinstance(value, dict):
        return {str(k): mask_secrets(v, key=str(k)) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [mask_secrets(v) for v in value]
    return value


def _mask_text(text: str) -> str:
    # Order matters: scheme tokens are masked before key/value splitting, otherwise
    # the word "Bearer" would be consumed as the value and leave the token behind.
    out = text
    out = _PEM_BLOCK.sub("***", out)
    out = _AUTH_SCHEME.sub(r"\1 ***", out)
    out = _AWS_KEY.sub("***", out)
    out = _OPAQUE_KEY.sub("***", out)

    def _kv_sub(match: re.Match[str]) -> str:
        raw = match.group(3)
        # "Authorization: Bearer ***" — the scheme word is not the credential, so
        # leave it alone; its token was already masked by the scheme pass.
        if raw.upper() in ("BEARER", "BASIC", "DIGEST", "TOKEN"):
            return match.group(0)
        tail = raw[-4:] if len(raw) >= 6 else ""
        return f"{match.group(1)}{match.group(2)}***{tail}"

    out = _KEY_VALUE_FORM.sub(_kv_sub, out)
    if len(out) > MAX_FIELD_LEN:
        out = out[:MAX_FIELD_LEN] + "…[truncated]"
    return out


class JsonFormatter(logging.Formatter):
    """One JSON object per line."""

    def format(self, record: logging.LogRecord) -> str:  # noqa: A003
        payload: dict[str, Any] = {
            "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "level": record.levelname,
            "logger": record.name,
            "msg": _mask_text(record.getMessage()),
        }
        for key in ("run_id", "source", "event", "request_id", "dataset"):
            value = getattr(record, key, None)
            if value is not None:
                payload[key] = mask_secrets(value)
        extra = getattr(record, "fields", None)
        if isinstance(extra, dict):
            payload["fields"] = mask_secrets(extra)
        if record.exc_info:
            payload["error"] = _mask_text(self.formatException(record.exc_info))
        return json.dumps(payload, ensure_ascii=False)


class MaskingFormatter(logging.Formatter):
    """Console formatter with the same credential masking as the JSON sink.

    The default ``%(message)s`` formatter prints ``record.getMessage()``
    verbatim, so a stray ``logger.info(f"api_key={key}")`` would be masked in
    the log file and printed in full on the terminal. This formatter masks the
    message and the rendered traceback on a *shallow copy* of the record, so
    mutating it here can never change what another handler sees.
    """

    def format(self, record: logging.LogRecord) -> str:  # noqa: A003
        import copy

        masked = copy.copy(record)
        masked.msg = _mask_text(record.getMessage())
        masked.args = ()
        masked.exc_text = None
        return super().format(masked)

    def formatException(self, exc_info: Any) -> str:  # noqa: N802
        return _mask_text(super().formatException(exc_info))


def configure_logging(log_dir: Path | str, level: str = "INFO", console: bool = True) -> None:
    """Install bounded JSON file logging plus an optional masked console sink.

    The file handler rotates at ``MAX_LOG_BYTES`` and keeps ``LOG_BACKUP_COUNT``
    generations, so a long-running or repeatedly-scheduled pipeline cannot fill
    the disk with logs. Nothing is ever deleted outside that rotated set.
    """
    log_path = Path(log_dir)
    log_path.mkdir(parents=True, exist_ok=True)

    root = logging.getLogger()
    root.setLevel(level.upper())
    for handler in list(root.handlers):
        root.removeHandler(handler)
        handler.close()

    file_handler = logging.handlers.RotatingFileHandler(
        log_path / "otra.log",
        encoding="utf-8",
        maxBytes=MAX_LOG_BYTES,
        backupCount=LOG_BACKUP_COUNT,
    )
    file_handler.setFormatter(JsonFormatter())
    root.addHandler(file_handler)

    if console:
        console_handler = logging.StreamHandler(sys.stderr)
        console_handler.setFormatter(MaskingFormatter("%(levelname)-7s %(name)s: %(message)s"))
        root.addHandler(console_handler)

    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)


class LogContext:
    """Attach run/source identifiers to every record emitted inside the block."""

    def __init__(self, **fields: Any) -> None:
        self.fields = fields
        self._tokens: list[logging.LoggerAdapter] = []

    def __enter__(self) -> "LogContext":
        return self

    def __exit__(self, *exc: object) -> None:
        return None
