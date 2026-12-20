"""Shared environment sanitization and secret redaction helpers (stdlib-only)."""

from __future__ import annotations

import re

DANGEROUS_ENV_KEYS = frozenset({
    "ASTERBRAID_MANAGER_TOKEN",
    "ASTERBRAID_VERIFIER_TOKEN",
    "ASTERBRAID_USER_SESSION",
    "ASTERBRAID_OWNER",
    "PYTHONPATH",
    "GIT_EXEC_PATH",
    "GIT_EDITOR",
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_COMMON_DIR",
})

REDACT_PATTERNS = (
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=\-]{8,}"),
    re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"(?i)\b(token|secret|password|passwd|api[_-]?key)\s*[:=]\s*['\"]?[^\s'\"]{8,}"),
)


def clean_child_env(environ, extra_strip=(), keep=()) -> dict:
    """Return a copy of `environ` with AsterBraid secrets and dangerous hook/loader vars stripped."""
    strip = {k.upper() for k in DANGEROUS_ENV_KEYS} | {k.upper() for k in extra_strip}
    keep_u = {k.upper() for k in keep}
    out = {}
    for key, val in environ.items():
        ku = key.upper()
        if ku in strip and ku not in keep_u:
            continue
        out[key] = val
    return out


def redact_text(text: str, extra_secrets=()) -> str:
    """Mask known secret patterns and explicit secret strings."""
    if not text:
        return ""
    out = str(text)
    for secret in extra_secrets:
        if secret and len(secret) >= 6:
            out = out.replace(secret, "[REDACTED]")
    for rx in REDACT_PATTERNS:
        out = rx.sub("[REDACTED]", out)
    return out
