"""Security controls: path confinement, SSRF, hashing, auth, sanitization, masking."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from otra.security import (
    PathViolation,
    UrlViolation,
    checksum_file,
    generate_token,
    html_escape,
    safe_join,
    sanitize_text,
    strip_control_chars,
    token_matches,
    validate_outbound_url,
    verify_manifest,
    write_manifest,
)
from otra.security.auth import TokenValidator, extract_bearer
from otra.security.paths import ensure_within
from otra.logging_setup import mask_secrets


class TestPathConfinement:
    @pytest.mark.parametrize(
        "segment",
        ["..", "../", "..\\secret", "/etc/passwd", "C:\\Windows\\System32", "..%2f", "a\x00b", ""],
    )
    def test_rejects_traversal_and_absolute(self, tmp_path: Path, segment: str) -> None:
        with pytest.raises(PathViolation):
            safe_join(tmp_path, segment)

    def test_rejects_nested_traversal(self, tmp_path: Path) -> None:
        with pytest.raises(PathViolation):
            safe_join(tmp_path, "data", "..", "..", "outside.txt")

    def test_allows_normal_relative_path(self, tmp_path: Path) -> None:
        target = safe_join(tmp_path, "parquet", "series.parquet")
        assert str(target).startswith(str(tmp_path.resolve()))

    def test_sibling_escape_blocked(self, tmp_path: Path) -> None:
        root = tmp_path / "root"
        root.mkdir()
        other = tmp_path / "other"
        other.mkdir()
        secret = other / "secret.txt"
        secret.write_text("secret", encoding="utf-8")
        # A path that exists outside the root must not be accepted by ensure_within.
        with pytest.raises(PathViolation):
            ensure_within(root, secret)
        # …and reaching it by traversal through safe_join must be refused.
        with pytest.raises(PathViolation):
            safe_join(root, "..", "other", "secret.txt")

    def test_ensure_within(self, tmp_path: Path) -> None:
        inside = tmp_path / "a" / "b.txt"
        inside.parent.mkdir(parents=True)
        inside.write_text("x", encoding="utf-8")
        assert ensure_within(tmp_path, inside) == inside.resolve()
        with pytest.raises(PathViolation):
            ensure_within(tmp_path, tmp_path.parent / "elsewhere.txt")


class TestSsrfProtection:
    @pytest.mark.parametrize(
        "url",
        [
            "ftp://example.com/data",
            "file:///etc/passwd",
            "http://example.com/insecure",
            "https://user:pass@example.com/",
            "javascript:alert(1)",
            "",
            "https:///nohost",
        ],
    )
    def test_rejects_dangerous_urls(self, url: str) -> None:
        with pytest.raises(UrlViolation):
            validate_outbound_url(url)

    @pytest.mark.parametrize(
        "url",
        [
            "https://127.0.0.1/latest/meta-data",
            "https://10.0.0.5/api",
            "https://192.168.1.1/admin",
            "https://172.16.0.1/",
            "https://169.254.169.254/meta-data",
            "https://[::1]/",
            "https://100.64.0.1/",
            "https://198.18.0.1/",
        ],
    )
    def test_rejects_internal_and_metadata_addresses(self, url: str) -> None:
        with pytest.raises(UrlViolation):
            validate_outbound_url(url, resolve=False)

    def test_host_not_in_allowlist(self) -> None:
        with pytest.raises(UrlViolation):
            validate_outbound_url(
                "https://evil.example.com/x",
                allowed_hosts={"api.worldbank.org"},
                resolve=False,
            )

    def test_allowlist_accepts_permitted_host(self) -> None:
        result = validate_outbound_url(
            "https://api.worldbank.org/v2/country/US",
            allowed_hosts={"api.worldbank.org"},
            resolve=False,
        )
        assert result.host == "api.worldbank.org"

    def test_invalid_hostname_is_blocked(self) -> None:
        with pytest.raises(UrlViolation):
            validate_outbound_url("https://does-not-exist.invalid/x")

    @pytest.mark.parametrize(
        "address",
        [
            # RFC 6052 well-known prefix and RFC 8215 local-use prefix. These
            # translate to the public IPv4 Internet on an IPv6-only host (the
            # environment this runs in resolves e.g. data-api.ecb.europa.eu to
            # 64:ff9b::...), so they must NOT be treated as internal.
            "64:ff9b::505a:101d",
            "64:ff9b:1::a00:1",
        ],
    )
    def test_nat64_prefixes_are_permitted(self, address: str) -> None:
        from otra.security.urls import _blocked_ip

        assert _blocked_ip(address) is False


class TestIntegrityHashing:
    def test_checksum_is_stable(self, tmp_path: Path) -> None:
        payload = b'{"value": 1}'
        f = tmp_path / "a.json"
        f.write_bytes(payload)
        assert checksum_file(f) == checksum_file(f)

    def test_checksum_detects_tampering(self, tmp_path: Path) -> None:
        f = tmp_path / "a.json"
        f.write_text('{"value": 1}', encoding="utf-8")
        original = checksum_file(f)
        f.write_text('{"value": 999999}', encoding="utf-8")
        assert checksum_file(f) != original

    def test_manifest_roundtrip_and_tamper_detection(self, tmp_path: Path) -> None:
        (tmp_path / "markets.json").write_text('{"last": 100}', encoding="utf-8")
        (tmp_path / "signals.json").write_text('{"state": "active"}', encoding="utf-8")
        write_manifest(
            tmp_path,
            ["markets.json", "signals.json"],
            {"generated_at": "2026-01-01T00:00:00Z", "schema_version": 1},
        )
        ok, problems = verify_manifest(tmp_path)
        assert ok, problems

        (tmp_path / "markets.json").write_text('{"last": 101}', encoding="utf-8")
        ok, problems = verify_manifest(tmp_path)
        assert not ok
        assert any("checksum mismatch" in p for p in problems)

    def test_manifest_detects_tampered_and_undeclared_files(self, tmp_path: Path) -> None:
        write_manifest(tmp_path, ["a.json"], {"generated_at": "x"})
        (tmp_path / "extra.json").write_text("{}", encoding="utf-8")
        ok, problems = verify_manifest(tmp_path)
        assert not ok
        assert any("undeclared" in p for p in problems)

    def test_missing_manifest_fails_closed(self, tmp_path: Path) -> None:
        ok, problems = verify_manifest(tmp_path)
        assert not ok
        assert problems

    def test_manifest_requires_same_algorithm(self, tmp_path: Path) -> None:
        (tmp_path / "manifest.json").write_text(
            json.dumps({"algorithm": "md5", "files": {}}), encoding="utf-8"
        )
        ok, problems = verify_manifest(tmp_path)
        assert not ok
        assert any("algorithm" in p for p in problems)


class TestAuthentication:
    def test_token_match_and_mismatch(self) -> None:
        token = generate_token()
        assert token_matches(token, token)
        assert not token_matches(token, token + "x")
        assert not token_matches("", token)
        assert not token_matches(token, "")

    def test_extractor(self) -> None:
        assert extract_bearer("Bearer abc.def-123") == "abc.def-123"
        assert extract_bearer("Basic abc") == ""
        assert extract_bearer(None) == ""
        assert extract_bearer("Bearer") == ""

    def test_validator_success(self) -> None:
        token = generate_token()
        validator = TokenValidator(token)
        assert validator.enabled
        assert validator.check(f"Bearer {token}").ok

    def test_validator_rejects_missing_and_wrong(self) -> None:
        validator = TokenValidator(generate_token())
        assert not validator.check(None).ok
        assert validator.check(None).reason == "missing_token"
        assert not validator.check("Bearer wrong-token").ok

    def test_disabled_endpoint_fails_closed(self) -> None:
        validator = TokenValidator("")
        assert not validator.enabled
        result = validator.check(None)
        assert not result.ok and result.reason == "disabled"

    def test_extra_whitespace_variants(self) -> None:
        token = generate_token()
        validator = TokenValidator(token)
        assert validator.check(f"Bearer   {token}  ").ok


class TestSanitization:
    def test_strips_control_and_bidi_characters(self) -> None:
        raw = "Rate\x00 decision‮smuggled​\x07 text"
        cleaned = strip_control_chars(raw)
        assert "\x00" not in cleaned
        assert "‮" not in cleaned
        assert "​" not in cleaned

    def test_sanitizes_and_bounds(self) -> None:
        out = sanitize_text("  hello \t\t world  ", max_length=8)
        assert out == "hello wor…" or len(out) <= 9

    def test_preserves_newlines_but_limits_runs(self) -> None:
        out = sanitize_text("a\n\n\n\nb")
        assert out.count("\n") <= 2

    def test_rejects_non_string(self) -> None:
        with pytest.raises(TypeError):
            strip_control_chars(123)  # type: ignore[arg-type]

    def test_html_escape_neutralizes_markup(self) -> None:
        assert "&lt;script&gt;" in html_escape('<script>alert("x")</script>')
        assert "&quot;" in html_escape('say "hi"')

    def test_length_cap_applies(self) -> None:
        assert len(sanitize_text("x" * 5000, max_length=100)) <= 101


class TestSecretMasking:
    def test_masks_key_value_forms(self) -> None:
        masked = mask_secrets("api_key=SUPERSECRETVALUE1234567890")
        assert "SUPERSECRETVALUE1234567890" not in masked
        assert "***" in masked

    def test_masks_bearer_tokens(self) -> None:
        masked = mask_secrets("Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.abc123def456")
        assert "eyJhbGciOiJIUzI1NiJ9" not in masked

    def test_masks_openai_style_keys(self) -> None:
        masked = mask_secrets("sk-proj-abcDEF1234567890abcd")
        assert "abcDEF1234567890" not in masked

    def test_masks_aws_keys(self) -> None:
        # AWS access key IDs are exactly AKIA + 16 uppercase characters.
        assert "AKIA" not in mask_secrets("AKIAI5XQXMPEXAMPLE22")
        assert "AKIAI5XQXMPEXAMPLE22" not in mask_secrets("id AKIAI5XQXMPEXAMPLE22 ok")

    def test_does_not_flag_short_non_keys(self) -> None:
        # Must not mangle ordinary text that merely resembles a prefix.
        assert mask_secrets("Dataset updated successfully") == "Dataset updated successfully"

    def test_masks_private_key_block(self) -> None:
        masked = mask_secrets("-----BEGIN RSA PRIVATE KEY-----\nMIIEpA==abc\n-----END RSA PRIVATE KEY-----")
        assert "MIIEpA==" not in masked
        assert "BEGIN" not in masked

    def test_masks_private_key_header_only(self) -> None:
        masked = mask_secrets("-----BEGIN PRIVATE KEY-----\nMIIEpA==abc")
        assert "MIIEpA==" not in masked

    def test_secret_named_dict_value_is_masked(self) -> None:
        masked = mask_secrets({"fred_api_key": "abcdefghijklmnop", "host": "api.example.org"})
        assert masked["fred_api_key"] == "***"
        assert masked["host"] == "api.example.org"

    def test_recursive_masking_of_structures(self) -> None:
        payload = {"nested": {"fred_api_key": "abcdefghijklmnop"}, "items": ["token: xyzsecret123456"]}
        masked = mask_secrets(payload)
        flat = json.dumps(masked)
        assert "abcdefghijklmnop" not in flat
        assert "xyzsecret123456" not in flat

    def test_leaves_ordinary_text_intact(self) -> None:
        assert mask_secrets("Dataset updated successfully") == "Dataset updated successfully"

    def test_truncates_huge_fields(self) -> None:
        masked = mask_secrets("x" * 5000)
        assert len(masked) <= 420


class TestLogSinksAreMasked:
    """Masking must hold for *every* sink, not only the JSON file.

    A secret written to the file but printed in full on the console still
    leaks - to a terminal buffer, a CI log or a screen share.
    """

    def test_console_formatter_masks_the_rendered_message(self) -> None:
        import io
        import logging

        from otra.logging_setup import MaskingFormatter

        stream = io.StringIO()
        handler = logging.StreamHandler(stream)
        handler.setFormatter(MaskingFormatter("%(levelname)-7s %(name)s: %(message)s"))
        logger = logging.getLogger("otra.tests.console")
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        try:
            logger.info("fetching with fred_api_key=SUPERSECRETVALUE1234567890")
            logger.info(
                "header %s",
                "Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.abc123def456",
            )
        finally:
            logger.removeHandler(handler)
            handler.close()

        out = stream.getvalue()
        assert "SUPERSECRETVALUE1234567890" not in out
        assert "eyJhbGciOiJIUzI1NiJ9" not in out
        assert "***" in out
        # Ordinary text is not mangled by masking.
        assert "fetching with" in out

    def test_console_formatter_masks_tracebacks(self) -> None:
        import io
        import logging

        from otra.logging_setup import MaskingFormatter

        stream = io.StringIO()
        handler = logging.StreamHandler(stream)
        handler.setFormatter(MaskingFormatter("%(message)s"))
        logger = logging.getLogger("otra.tests.console.exc")
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        try:
            try:
                raise RuntimeError("failed with token=SUPERSECRETVALUE1234567890")
            except RuntimeError:
                logger.exception("job failed")
        finally:
            logger.removeHandler(handler)
            handler.close()

        out = stream.getvalue()
        assert "job failed" in out
        assert "SUPERSECRETVALUE1234567890" not in out

    def test_console_and_file_sinks_are_both_masked(
        self, tmp_path, capsys
    ) -> None:
        import logging

        from otra.logging_setup import configure_logging

        root = logging.getLogger()
        saved_handlers = list(root.handlers)
        saved_level = root.level
        try:
            for handler in saved_handlers:
                root.removeHandler(handler)
            configure_logging(tmp_path, level="INFO", console=True)
            logging.getLogger("otra.tests.sinks").info(
                "using fred_api_key=SUPERSECRETVALUE1234567890"
            )
            console_out = capsys.readouterr().err
            file_out = (tmp_path / "otra.log").read_text(encoding="utf-8")
        finally:
            for handler in list(root.handlers):
                root.removeHandler(handler)
                handler.close()
            for handler in saved_handlers:
                root.addHandler(handler)
            root.setLevel(saved_level)

        for sink, text in (("console", console_out), ("file", file_out)):
            assert "SUPERSECRETVALUE1234567890" not in text, sink
            assert "***" in text, sink

    def test_log_file_rotation_is_bounded(self, tmp_path) -> None:
        """The log must rotate instead of growing without limit."""
        import logging

        from otra.logging_setup import LOG_BACKUP_COUNT, MAX_LOG_BYTES, configure_logging

        root = logging.getLogger()
        saved_handlers = list(root.handlers)
        saved_level = root.level
        try:
            for handler in saved_handlers:
                root.removeHandler(handler)
            configure_logging(tmp_path, level="INFO", console=False)
            handler = root.handlers[0]
            assert isinstance(handler, logging.handlers.RotatingFileHandler)
            assert handler.maxBytes == MAX_LOG_BYTES
            assert handler.backupCount == LOG_BACKUP_COUNT
        finally:
            for handler in list(root.handlers):
                root.removeHandler(handler)
                handler.close()
            for handler in saved_handlers:
                root.addHandler(handler)
            root.setLevel(saved_level)
