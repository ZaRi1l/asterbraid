"""Secret masking and leak detection for PoC evidence (design M0-STRATEGY section 7.7)."""

from __future__ import annotations

import os
import re
from pathlib import Path

MASK = "[REDACTED]"
LONG_MASK = "[REDACTED-LONG]"
_KEYWORD = r"(?:token|secret|password|passwd|api[_-]?key|authorization|cookie|bearer|credential)"
_KEY = rf"[A-Za-z0-9_.\-]*{_KEYWORD}[A-Za-z0-9_.\-]*"

# 1. key-value forms whose key names a secret
_JSON_KV = re.compile(rf'("{_KEY}"\s*:\s*)("(?:[^"\\]|\\.)*"|[^,\}}\]\s]+)', re.IGNORECASE)
_ENV_KV = re.compile(rf"(?m)(\b{_KEY}=)([^\s&\"']+)", re.IGNORECASE)
_HEADER_KV = re.compile(rf"(?m)(\b{_KEY}:[ \t]*)(?!\[REDACTED)([^\s\"',][^\r\n\"',]*)", re.IGNORECASE)

# 2. secret shapes
_SHAPES = [
    re.compile(r"\bBearer\s+(?!\[REDACTED)[A-Za-z0-9._~+/=\-]{8,}", re.IGNORECASE),
    re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"\beyJ[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+"),
    re.compile(r"(?<=://)[^/\s:@]+:[^/\s@]+(?=@)"),
    re.compile(r"(?i)(?<=[?&]password=)[^&\s\"']+"),
]
# 3b. model route prefixes such as "<route>/claude-..." name the user's own routing setup;
#     the three provider ids themselves are kept
_ROUTE = re.compile(r"(?<![A-Za-z0-9_\-.])(?!(?:claude|codex|antigravity)/)[a-z][a-z0-9]{1,15}/"
                    r"(?=claude-(?:haiku|sonnet|opus|fable)|gpt-\d|gemini-\d)")
# 4. long opaque runs (base64 / hex); a 40-char hex git SHA is kept
_LONG = re.compile(r"(?<![A-Za-z0-9+/=_\-])[A-Za-z0-9+/_\-]{40,}={0,2}(?![A-Za-z0-9+/=_\-])")
_SHA1 = re.compile(r"[0-9a-f]{40}")


def _mask_value(m: re.Match) -> str:
    value = m.group(2)
    if MASK in value:
        return m.group(0)
    if value.startswith('"'):
        return f'{m.group(1)}"{MASK}"'
    return f"{m.group(1)}{MASK}"


def _mask_long(m: re.Match) -> str:
    s = m.group(0)
    if _SHA1.fullmatch(s):
        return s
    if not (re.search(r"\d", s) and re.search(r"[A-Za-z]", s)):
        return s  # plain words or paths without digits are not opaque secrets
    parts = [p for p in re.split(r"[/_\-.]", s) if p]
    if len(parts) > 1 and all(len(p) <= 20 and not (re.search(r"[a-z]", p) and re.search(r"[A-Z]", p)
                                                    and re.search(r"\d", p)) for p in parts) \
            and "+" not in s and not s.endswith("="):
        return s  # readable path/name: short segments without mixed-case+digit noise
    return LONG_MASK


def _path_variants(path: os.PathLike | str) -> list[str]:
    p = os.fspath(path)
    out = {p, p.replace("\\", "/"), p.replace("\\", "\\\\"), p.replace("/", "\\")}
    try:
        r = os.path.realpath(p)
        out |= {r, r.replace("\\", "/"), r.replace("\\", "\\\\")}
    except OSError:
        pass
    return sorted((v for v in out if v), key=len, reverse=True)


def _replace_ci(text: str, needle: str, repl: str) -> str:
    return re.sub(re.escape(needle), lambda _m: repl, text, flags=re.IGNORECASE)


def redact(text: str, *, home: os.PathLike | str | None = None, run_dir: os.PathLike | str | None = None) -> str:
    if not text:
        return text
    if run_dir:
        for v in _path_variants(run_dir):
            text = _replace_ci(text, v, "<run>")
    home = home if home is not None else Path.home()
    for v in _path_variants(home):
        text = _replace_ci(text, v, "%USERPROFILE%")
    text = _ROUTE.sub("[route]/", text)
    text = _JSON_KV.sub(_mask_value, text)
    text = _ENV_KV.sub(_mask_value, text)
    text = _HEADER_KV.sub(_mask_value, text)
    for pattern in _SHAPES:
        text = pattern.sub(MASK, text)
    text = _LONG.sub(_mask_long, text)
    return text


def find_secrets(text: str, *, forbidden: tuple[str, ...] | list[str] = ()) -> list[str]:
    """Secret shapes (rules 1-2) still present after masking, plus any forbidden word
    (for example names of user-defined providers). Returns short descriptions, never the value."""
    found = []
    for pattern in (_JSON_KV, _ENV_KV, _HEADER_KV):
        for m in pattern.finditer(text):
            value = m.group(2).strip('"')
            if value and MASK not in value and value.lower() not in ("null", "true", "false", "none", "") \
                    and not re.fullmatch(r"-?\d+(\.\d+)?", value):
                found.append(f"unmasked value for key at offset {m.start()}")
    for pattern in _SHAPES:
        for m in pattern.finditer(text):
            if MASK not in m.group(0):
                found.append(f"secret shape {pattern.pattern[:24]!r} at offset {m.start()}")
    for i, word in enumerate(forbidden):
        if word and re.search(rf"(?<![A-Za-z0-9]){re.escape(word)}(?![A-Za-z0-9])", text, re.IGNORECASE):
            found.append(f"forbidden word #{i} present")
    return found
