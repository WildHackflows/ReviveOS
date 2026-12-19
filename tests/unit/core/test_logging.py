"""The log redaction filter is the only thing keeping secrets out of logs."""

from __future__ import annotations

import json

import pytest
from revive_core.logging import json_log, redact

# Redaction tests must contain secret-shaped literals; this file-level pragma is the
# documented escape hatch (see tools/check_global_rules.py ALLOW_FILE_PRAGMA).
# check_global_rules: allow-secret-file


@pytest.mark.parametrize(
    ("raw", "must_not_contain", "must_contain"),
    [
        ("token sk-abc123DEF456ghi789", "sk-abc123DEF456ghi789", "[REDACTED]"),
        ("token ghp_abc123DEF456ghi789", "ghp_abc123DEF456ghi789", "[REDACTED]"),
        ("Authorization: Bearer eyJhbGciOi.xxxx.yyyy", "eyJhbGciOi.xxxx.yyyy", "Bearer [REDACTED]"),
        ("authorization: bearer lowercase.token.value", "lowercase.token.value", "Bearer [REDACTED]"),
        ("user alice@example.com logged in", "alice@example.com", "[REDACTED]@example.com"),
    ],
)
def test_redact_removes_each_secret_shape(raw: str, must_not_contain: str, must_contain: str) -> None:
    redacted = redact(raw)
    assert must_not_contain not in redacted, redacted
    assert must_contain in redacted, redacted


def test_redact_keeps_non_secret_text_intact() -> None:
    text = "build failed in package.json at line 3; sent to api.openai.com"
    assert redact(text) == text


def test_json_log_applies_redaction_to_every_field() -> None:
    line = json_log(
        "pipeline.failed",
        error="Authorization: Bearer abc.def.ghi",
        user="someone@example.org",
        plain="no secret here",
    )
    parsed = json.loads(line)
    assert parsed["event"] == "pipeline.failed"
    assert "abc.def.ghi" not in line
    assert "someone@example.org" not in line
    assert parsed["plain"] == "no secret here"
    assert parsed["user"] == "[REDACTED]@example.org"
