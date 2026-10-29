"""Text hygiene for content that crosses a trust boundary.

Source data, third-party feeds and AI output all arrive as untrusted strings.
They are normalized here before being stored or rendered.
"""

from __future__ import annotations

import html
import re
import unicodedata

# C0/C1 controls except tab and newline, plus format/control characters used in
# text-smuggling (bidi overrides, zero-width joiners are allowed to remain only
# where they are meaningful — they are stripped by default as they carry no data).
_CONTROL_RE = re.compile(
    "[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f"
    "\u200b\u200c\u200d\u2060\ufeff"
    "\u202a-\u202e\u2066-\u2069]"
)
_WS_RE = re.compile(r"[ \t\f\v]+")
_MULTI_NL_RE = re.compile(r"\n{3,}")

DEFAULT_MAX_LENGTH = 2000


def strip_control_chars(value: str) -> str:
    """Remove control and invisible formatting characters, keeping \\n and \\t."""
    if not isinstance(value, str):
        raise TypeError("strip_control_chars expects str")
    return _CONTROL_RE.sub("", unicodedata.normalize("NFC", value))


def sanitize_text(value: str, *, max_length: int = DEFAULT_MAX_LENGTH) -> str:
    """Normalize untrusted text: strip controls, collapse whitespace, bound length.

    The result is safe to store and safe to render through a normal template
    engine. It is *not* HTML — use :func:`html_escape` at the rendering boundary.
    """
    cleaned = strip_control_chars(value)
    cleaned = cleaned.replace("\r\n", "\n").replace("\r", "\n")
    lines = [_WS_RE.sub(" ", line).strip() for line in cleaned.split("\n")]
    cleaned = "\n".join(lines)
    cleaned = _MULTI_NL_RE.sub("\n\n", cleaned).strip()
    if len(cleaned) > max_length:
        cleaned = cleaned[:max_length].rstrip() + "…"
    return cleaned


def html_escape(value: str) -> str:
    """Escape text for an HTML text or attribute context."""
    return html.escape(sanitize_text(value), quote=True)


def sanitize_mapping(
    values: dict[str, str],
    *,
    max_length: int = DEFAULT_MAX_LENGTH,
    allow_empty: bool = True,
) -> dict[str, str]:
    """Sanitize every string value of a flat mapping."""
    out: dict[str, str] = {}
    for key, value in values.items():
        if not isinstance(value, str):
            continue
        cleaned = sanitize_text(value, max_length=max_length)
        if not cleaned and not allow_empty:
            continue
        out[key] = cleaned
    return out
