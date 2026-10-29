"""Security helpers shared by the pipeline, the API and snapshot publication."""

from __future__ import annotations

from otra.security.auth import TokenValidator, generate_token, token_matches
from otra.security.hashing import (
    checksum_bytes,
    checksum_file,
    verify_manifest,
    write_manifest,
)
from otra.security.paths import PathViolation, safe_join
from otra.security.sanitize import html_escape, sanitize_mapping, sanitize_text, strip_control_chars
from otra.security.urls import UrlViolation, validate_outbound_url

__all__ = [
    "TokenValidator",
    "generate_token",
    "token_matches",
    "checksum_bytes",
    "checksum_file",
    "verify_manifest",
    "write_manifest",
    "PathViolation",
    "safe_join",
    "sanitize_text",
    "strip_control_chars",
    "html_escape",
    "sanitize_mapping",
    "UrlViolation",
    "validate_outbound_url",
]
