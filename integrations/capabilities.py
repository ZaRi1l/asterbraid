"""Common capability table (M1-EFFORT-DESIGN 2026-12-10-1633 §4.6·§4.7, schema 1).

Read-only access to ``capabilities.json``. Nothing here writes the table: a person edits the file
together with the evidence it cites and commits it. Importing this module reads no files.

Display rule: say "지원" (supported) only when ``is_supported`` is True. Anything unreadable or
missing is shown as not supported (fail closed).

Python 3.8 compatible, standard library only.
"""

import copy
import datetime
import json
import re
from pathlib import Path

VALUES = ("supported", "partial", "unsupported", "unverified")
MODES = ("legacy-claude", "native-agy", "paseo")
PROVIDERS = ("claude-code", "agy", "codex")
ROLES = ("*", "manager", "implementer", "verifier", "architect", "researcher", "designer", "Explore")
LABELS = {"supported": "지원", "partial": "부분 지원", "unsupported": "미지원", "unverified": "미지원(적용 확인 안 됨)"}
DEFAULT_PATH = Path(__file__).with_name("capabilities.json")

ROW_KEYS = ("mode", "provider", "role", "capability", "value", "evidence", "checkedAt", "note")
CAPABILITY_RE = re.compile(r"^[a-z][a-z0-9-]{0,63}$")
DATE_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
NOTE_MAX = 1000


class CapabilityError(ValueError):
    pass


def _fail(path, where, why):
    raise CapabilityError("{}: {}: {}".format(path, where, why))


def _valid_date(text):
    if not DATE_RE.match(text):
        return False
    try:
        datetime.date(int(text[0:4]), int(text[5:7]), int(text[8:10]))
    except ValueError:
        return False
    return True


def _valid_evidence(text):
    if not text or "\\" in text or text.startswith("/") or re.match(r"^[A-Za-z]:", text):
        return False
    parts = text.split("/")
    return all(p not in ("", ".", "..") for p in parts)


def _check_row(path, i, row):
    where = "rows[{}]".format(i)
    if not isinstance(row, dict):
        _fail(path, where, "행은 객체여야 한다")
    keys = set(row)
    missing = [k for k in ROW_KEYS if k not in keys]
    extra = sorted(keys - set(ROW_KEYS))
    if missing:
        _fail(path, "{}.{}".format(where, missing[0]), "필드가 없다")
    if extra:
        _fail(path, "{}.{}".format(where, extra[0]), "모르는 필드")
    allowed = {"mode": MODES, "provider": PROVIDERS, "role": ROLES, "value": VALUES}
    for field, choices in allowed.items():
        if not isinstance(row[field], str) or row[field] not in choices:
            _fail(path, "{}.{}".format(where, field), "허용 값이 아니다: {!r}".format(row[field]))
    cap = row["capability"]
    if not isinstance(cap, str) or not CAPABILITY_RE.match(cap):
        _fail(path, where + ".capability", "이름 형식이 아니다: {!r}".format(cap))
    ev = row["evidence"]
    if ev is not None and (not isinstance(ev, str) or not _valid_evidence(ev)):
        _fail(path, where + ".evidence", "저장소 상대 경로('/' 구분, '..' 없음)가 아니다: {!r}".format(ev))
    at = row["checkedAt"]
    if at is not None and (not isinstance(at, str) or not _valid_date(at)):
        _fail(path, where + ".checkedAt", "YYYY-MM-DD가 아니다: {!r}".format(at))
    note = row["note"]
    if not isinstance(note, str) or len(note) > NOTE_MAX:
        _fail(path, where + ".note", "문자열(1000자 이하)이 아니다")
    if row["value"] in ("supported", "partial", "unsupported") and (ev is None or at is None):
        _fail(path, where + ".value", "{}에는 evidence와 checkedAt이 있어야 한다(C-2)".format(row["value"]))
    if row["value"] == "partial" and not note.strip():
        _fail(path, where + ".note", "partial에는 무엇이 되고 안 되는지 note가 있어야 한다(C-3)")


def load(path=None):
    """Validated rows (deep copies). Any problem raises CapabilityError; never returns some rows."""
    path = Path(path) if path is not None else DEFAULT_PATH
    try:
        raw = path.read_bytes()
    except OSError as e:
        _fail(path, "file", "읽지 못했다({})".format(type(e).__name__))
    if raw.startswith(b"\xef\xbb\xbf"):
        _fail(path, "file", "BOM이 있다(UTF-8, BOM 없음이어야 한다)")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        _fail(path, "file", "UTF-8이 아니다")
    try:
        data = json.loads(text)
    except ValueError:
        _fail(path, "file", "JSON이 아니다")
    if not isinstance(data, dict):
        _fail(path, "file", "최상위는 객체여야 한다")
    extra = sorted(set(data) - {"schema", "rows"})
    if extra:
        _fail(path, extra[0], "모르는 최상위 키")
    if "schema" not in data or type(data["schema"]) is not int or data["schema"] != 1:
        _fail(path, "schema", "정수 1이어야 한다")
    if not isinstance(data.get("rows"), list):
        _fail(path, "rows", "배열이어야 한다")
    seen = set()
    for i, row in enumerate(data["rows"]):
        _check_row(path, i, row)
        key = (row["mode"], row["provider"], row["role"], row["capability"])
        if key in seen:
            _fail(path, "rows[{}]".format(i), "같은 (mode, provider, role, capability) 행이 또 있다(C-1): {}".format(
                "/".join(key)))
        seen.add(key)
    return copy.deepcopy(data["rows"])


def lookup(rows, mode, provider, role, capability):
    """Exact role row, then the role '*' row, else a synthesized 'unverified' row. Unknown keys raise."""
    if mode not in MODES:
        raise CapabilityError("모르는 mode: {!r}".format(mode))
    if provider not in PROVIDERS:
        raise CapabilityError("모르는 provider: {!r}".format(provider))
    if role not in ROLES:
        raise CapabilityError("모르는 role: {!r}".format(role))
    if not isinstance(capability, str) or not CAPABILITY_RE.match(capability):
        raise CapabilityError("모르는 capability 이름: {!r}".format(capability))
    for want in (role, "*"):
        for row in rows:
            if (row.get("mode"), row.get("provider"), row.get("role"), row.get("capability")) == (
                    mode, provider, want, capability):
                return copy.deepcopy(row)
    return {"mode": mode, "provider": provider, "role": role, "capability": capability, "value": "unverified",
            "evidence": None, "checkedAt": None, "note": "표에 없음"}


def is_supported(rows, mode, provider, role, capability):
    return lookup(rows, mode, provider, role, capability)["value"] == "supported"


def label(value):
    if not isinstance(value, str) or value not in LABELS:
        raise CapabilityError("모르는 value: {!r}".format(value))
    return LABELS[value]
