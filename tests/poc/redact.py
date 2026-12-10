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


# a path separator at any JSON escape depth: "/", "\", "\\", "\\\\", ...
_SEP = r"(?:\\+|/)"
# any Windows user profile folder ("C:\Users\<name>") at any escape depth
_PROFILE = re.compile(rf"\b[A-Za-z]:{_SEP}Users{_SEP}(?!%USERPROFILE%)[^\\/\s\"'<>|:*?%]+", re.IGNORECASE)
_SID = re.compile(r"\bS-1-5-21(?:-\d+){3,4}\b")
SID_MASK = "[SID]"


def _path_patterns(path: os.PathLike | str) -> list[re.Pattern]:
    """One pattern per spelling of the path (as given and resolved) that matches it with any
    separator at any escape depth, case-insensitively, and not as a prefix of a longer name."""
    p = os.fspath(path)
    spellings = {p}
    try:
        spellings.add(os.path.realpath(p))
    except OSError:
        pass
    out = []
    for s in sorted((s for s in spellings if s), key=len, reverse=True):
        parts = [re.escape(x) for x in re.split(r"[\\/]+", s) if x]
        if parts:
            out.append(re.compile(_SEP.join(parts) + r"(?![A-Za-z0-9_.\-])", re.IGNORECASE))
    return out


def redact(text: str, *, home: os.PathLike | str | None = None, run_dir: os.PathLike | str | None = None) -> str:
    if not text:
        return text
    if run_dir:
        for pat in _path_patterns(run_dir):
            text = pat.sub("<run>", text)
    home = home if home is not None else Path.home()
    for pat in _path_patterns(home):
        text = pat.sub("%USERPROFILE%", text)
    text = _PROFILE.sub("%USERPROFILE%", text)
    text = _SID.sub(SID_MASK, text)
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
    for pattern, what in ((_PROFILE, "user profile path"), (_SID, "Windows SID")):
        for m in pattern.finditer(text):
            found.append(f"{what} at offset {m.start()}")
    for i, word in enumerate(forbidden):
        if word and re.search(rf"(?<![A-Za-z0-9]){re.escape(word)}(?![A-Za-z0-9])", text, re.IGNORECASE):
            found.append(f"forbidden word #{i} present")
    return found
