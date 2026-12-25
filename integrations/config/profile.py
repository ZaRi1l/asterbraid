"""Platform-neutral AsterBraid configuration loader & writer (`.asterbraid/config.json`).

Backward-compatible: projects without `.asterbraid/config.json` fall back cleanly
to existing `.claude/agents/*.md` frontmatter and `auto.config.json`.
Supports latest Antigravity (Gemini 4 Carbon/Neon/Helium/Hydrogen/Orchestrator),
Claude Code, and future Codex model + effort + routing policy (`fixed` / `adaptive`).
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import time
from pathlib import Path

CONFIG_REL = ".asterbraid/config.json"
SCHEMA_VERSION = 1
VALID_PROVIDERS = ("agy", "claude", "codex")
VALID_LANGUAGES = ("en", "ko")
VALID_EFFORTS = ("low", "medium", "high", "xhigh", "max")
VALID_POLICIES = ("fixed", "adaptive")
VALID_ROLES = ("manager", "implementer", "verifier", "architect", "researcher", "designer", "explore")
SUBAGENT_ROLES = ("implementer", "verifier", "architect", "researcher", "designer", "explore")

# Known Antigravity (agy) model catalog (2026-12) and supported thinking levels.
# Custom/future model slugs from `agy models` are also permitted without code changes.
AGY_MODEL_CATALOG = (
    {"id": "inherit", "label": "Inherit (세션 모델)", "efforts": ()},
    {"id": "Gemini Hydrogen", "label": "Gemini 4 Hydrogen (경량/전 요금제)", "efforts": ("low", "medium", "high", "xhigh")},
    {"id": "Gemini Helium", "label": "Gemini Helium (고속/병렬)", "efforts": ("low", "medium", "high", "xhigh")},
    {"id": "Gemini Neon", "label": "Gemini 4 Neon (올라운더 플래그십)", "efforts": ("low", "medium", "high", "xhigh")},
    {"id": "Gemini Carbon", "label": "Gemini 4 Carbon (심층 추론/설계)", "efforts": ("low", "medium", "high")},
    {"id": "Claude Sonnet 5.5", "label": "Claude Sonnet 5.5", "efforts": ("low", "medium", "high", "max")},
    {"id": "Claude Opus 5.5", "label": "Claude Opus 5.5", "efforts": ("low", "medium", "high", "max")},
    {"id": "Orchestrator (Neon)", "label": "Orchestrator (Neon+Executor)", "efforts": ()},
    {"id": "Orchestrator (Carbon)", "label": "Orchestrator (Carbon+Executor)", "efforts": ()},
    {"id": "flash_lite", "label": "flash_lite (티어 별칭)", "efforts": ()},
    {"id": "flash", "label": "flash (티어 별칭)", "efforts": ()},
    {"id": "pro", "label": "pro (티어 별칭)", "efforts": ()},
)

CLAUDE_MODEL_CATALOG = (
    {"id": "haiku", "label": "Haiku (경량)", "efforts": ()},
    {"id": "sonnet", "label": "Sonnet (균형)", "efforts": ()},
    {"id": "opus", "label": "Opus (고성능)", "efforts": ()},
    {"id": "fable", "label": "Fable (심층 설계)", "efforts": ()},
)

AGY_PRESETS = {
    "default": {
        "implementer": {"model": "Gemini Neon", "effort": "medium"},
        "verifier": {"model": "Gemini Neon", "effort": "high"},
        "architect": {"model": "Gemini Carbon", "effort": "high"},
        "researcher": {"model": "Gemini Helium", "effort": "medium"},
        "designer": {"model": "Gemini Helium", "effort": "high"},
        "explore": {"model": "Gemini Helium", "effort": "low"},
    },
    "economy": {
        "implementer": {"model": "Gemini Helium", "effort": "medium"},
        "verifier": {"model": "Gemini Helium", "effort": "high"},
        "architect": {"model": "Gemini Neon", "effort": "high"},
        "researcher": {"model": "Gemini Helium", "effort": "low"},
        "designer": {"model": "Gemini Helium", "effort": "medium"},
        "explore": {"model": "Gemini Helium", "effort": "low"},
    },
    "balanced": {
        "implementer": {"model": "Gemini Helium", "effort": "high"},
        "verifier": {"model": "Gemini Neon", "effort": "high"},
        "architect": {"model": "Gemini Carbon", "effort": "high"},
        "researcher": {"model": "Gemini Helium", "effort": "medium"},
        "designer": {"model": "Gemini Neon", "effort": "medium"},
        "explore": {"model": "Gemini Helium", "effort": "low"},
    },
    "performance": {
        "implementer": {"model": "Gemini Neon", "effort": "high"},
        "verifier": {"model": "Gemini Carbon", "effort": "high"},
        "architect": {"model": "Gemini Carbon", "effort": "high"},
        "researcher": {"model": "Gemini Neon", "effort": "medium"},
        "designer": {"model": "Gemini Neon", "effort": "high"},
        "explore": {"model": "Gemini Helium", "effort": "medium"},
    },
    "inherit": {r: {"model": "inherit"} for r in SUBAGENT_ROLES},
}

EFFORT_DISPLAY = {"low": "Low", "medium": "Medium", "high": "High", "xhigh": "XHigh", "max": "XHigh"}


class ConfigError(Exception):
    """Raised when `.asterbraid/config.json` has invalid schema or values."""


def format_agy_subagent_model(model: str, effort: str | None = None) -> str:
    """Format model + effort into `invoke_subagent` `Model` parameter form (e.g. `Gemini Neon (Medium)`)."""
    if not model or model == "inherit":
        return "inherit"
    entry = next((m for m in AGY_MODEL_CATALOG if m["id"] == model), None)
    if entry and entry["efforts"] and effort:
        eff = effort.lower()
        if eff in entry["efforts"]:
            return f"{model} ({EFFORT_DISPLAY.get(eff, eff.title())})"
    return model


def default_profile() -> dict:
    return {
        "schema_version": SCHEMA_VERSION,
        "language": "en",
        "default_provider": "agy",
        "providers": {
            "agy": {
                "mode": "native",
                "default_effort": "low",
                "model_policy": "fixed",
                "max_model": "Gemini Neon (High)",
                "roles": {r: dict(v) for r, v in AGY_PRESETS["default"].items()},
            },
            "claude": {"preset": "default", "roles": {}},
            "codex": {"enabled": False, "roles": {}},
        },
    }


def validate_profile(data: dict) -> dict:
    if not isinstance(data, dict):
        raise ConfigError("config.json root must be a JSON object")
    sv = data.get("schema_version", SCHEMA_VERSION)
    if sv != SCHEMA_VERSION:
        raise ConfigError(f"unsupported schema_version: {sv!r} (expected {SCHEMA_VERSION})")
    lang = data.get("language", "en")
    if lang not in VALID_LANGUAGES:
        raise ConfigError(f"invalid language: {lang!r}")
    default_prov = data.get("default_provider", "agy")
    if default_prov not in VALID_PROVIDERS:
        raise ConfigError(f"invalid default_provider: {default_prov!r}")
    providers = data.get("providers", {})
    if not isinstance(providers, dict):
        raise ConfigError("providers must be an object")
    for prov, cfg in providers.items():
        if prov not in VALID_PROVIDERS:
            raise ConfigError(f"unknown provider: {prov!r}")
        if not isinstance(cfg, dict):
            raise ConfigError(f"providers.{prov} must be an object")
        if "default_effort" in cfg and cfg["default_effort"] not in VALID_EFFORTS:
            raise ConfigError(f"invalid providers.{prov}.default_effort: {cfg['default_effort']!r}")
        if "model_policy" in cfg and cfg["model_policy"] not in VALID_POLICIES:
            raise ConfigError(f"invalid providers.{prov}.model_policy: {cfg['model_policy']!r}")
        if "max_model" in cfg and cfg["max_model"] is not None:
            if not isinstance(cfg["max_model"], str) or not cfg["max_model"].strip():
                raise ConfigError(f"invalid providers.{prov}.max_model")
        roles = cfg.get("roles", {})
        if not isinstance(roles, dict):
            raise ConfigError(f"providers.{prov}.roles must be an object")
        for role, rcfg in roles.items():
            if role not in VALID_ROLES:
                raise ConfigError(f"unknown role in providers.{prov}.roles: {role!r}")
            if not isinstance(rcfg, dict):
                raise ConfigError(f"providers.{prov}.roles.{role} must be an object")
            if "model" in rcfg and rcfg["model"] is not None:
                if not isinstance(rcfg["model"], str) or not rcfg["model"].strip():
                    raise ConfigError(f"invalid model for {prov}.{role}")
            if "effort" in rcfg and rcfg["effort"] is not None and rcfg["effort"] not in VALID_EFFORTS:
                raise ConfigError(f"invalid effort for {prov}.{role}: {rcfg['effort']!r}")
    return {
        "schema_version": sv,
        "language": lang,
        "default_provider": default_prov,
        "providers": providers,
    }


def load_profile(root: Path) -> dict:
    """Load `<root>/.asterbraid/config.json`, or return `default_profile()` if absent."""
    path = Path(root) / CONFIG_REL
    if not path.is_file():
        return default_profile()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise ConfigError(f"failed to read {CONFIG_REL}: {e}")
    return validate_profile(raw)


def save_profile(root: Path, data: dict) -> Path:
    """Validate and atomically write `<root>/.asterbraid/config.json`."""
    clean = validate_profile(data)
    path = Path(root) / CONFIG_REL
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(clean, ensure_ascii=False, indent=2) + "\n"
    tmp = path.parent / f"{path.name}.{os.getpid()}.tmp"
    try:
        with tmp.open("w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        for attempt in range(40):
            try:
                os.replace(str(tmp), str(path))
                break
            except PermissionError:
                if attempt == 39:
                    raise
                time.sleep(0.05)
    finally:
        with contextlib.suppress(OSError):
            tmp.unlink()
    return path


AGENT_FILE_MAP = {
    "implementer": "implementer.md",
    "verifier": "verifier.md",
    "architect": "architect.md",
    "researcher": "researcher.md",
    "designer": "designer.md",
    "explore": "asterbraid-explore.md",
}

# agy CLI's `.agents/agents/*.md` YAML frontmatter parser only accepts coarse tier strings
# (`inherit`, `flash_lite`, `flash`, `pro`) and silently skips agent files with display names
# like `Gemini Neon (Medium)` or `Claude Sonnet 5.5 (High)`. Keeping frontmatter at `inherit`
# also matches `integrations/agy/overlay/build.py` and `install.py check`, while per-role
# model/effort selection is read from `.asterbraid/config.json` and passed to `invoke_subagent`.
AGY_FRONTMATTER_MODEL = "inherit"


def sync_agy_agent_models(root: Path, data: dict) -> list[str]:
    """Ensure `.agents/agents/*.md` frontmatter keeps `model: inherit` (healing stale display names).

    Per-role AGY models/efforts live in `.asterbraid/config.json` and are passed via
    `invoke_subagent(Model=...)` by manager. Writing display names into `.agents/agents/*.md`
    causes `agy` to silently drop those subagents at discovery time.

    Returns list of updated relative file paths. Leaves already-valid or missing files untouched.
    """
    agents_dir = Path(root) / ".agents" / "agents"
    if not agents_dir.is_dir():
        return []
    updated = []
    target_model = AGY_FRONTMATTER_MODEL
    for _role, filename in AGENT_FILE_MAP.items():
        md_path = agents_dir / filename
        if not md_path.is_file() or md_path.is_symlink():
            continue
        raw = md_path.read_text(encoding="utf-8")
        if not raw.startswith("---"):
            continue
        end = raw.find("\n---", 3)
        if end == -1:
            continue
        head = raw[:end]
        tail = raw[end:]
        lines = head.splitlines(keepends=True)
        changed = False
        new_lines = []
        found = False
        for line in lines:
            if line.startswith("model:"):
                found = True
                eol = "\r\n" if line.endswith("\r\n") else ("\n" if line.endswith("\n") else "")
                replacement = f"model: {target_model}{eol}"
                if replacement != line:
                    changed = True
                new_lines.append(replacement)
            else:
                new_lines.append(line)
        if not found:
            eol = "\r\n" if "\r\n" in head else "\n"
            new_lines.append(f"model: {target_model}{eol}")
            changed = True
        if changed:
            tmp = md_path.parent / f"{md_path.name}.{os.getpid()}.tmp"
            try:
                with tmp.open("w", encoding="utf-8", newline="") as fh:
                    fh.write("".join(new_lines) + tail)
                    fh.flush()
                    os.fsync(fh.fileno())
                for attempt in range(40):
                    try:
                        os.replace(str(tmp), str(md_path))
                        break
                    except PermissionError:
                        if attempt == 39:
                            raise
                        time.sleep(0.05)
            finally:
                with contextlib.suppress(OSError):
                    tmp.unlink()
            updated.append(f".agents/agents/{filename}")
    if updated:
        manifest_path = Path(root) / ".agents" / "asterbraid" / "manifest.json"
        if manifest_path.is_file() and not manifest_path.is_symlink():
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                if isinstance(manifest, dict) and isinstance(manifest.get("files"), dict):
                    for rel in updated:
                        if rel in manifest["files"]:
                            digest = hashlib.sha256((Path(root) / rel).read_bytes()).hexdigest()
                            manifest["files"][rel] = digest
                    text = json.dumps(manifest, sort_keys=True, ensure_ascii=False, indent=2) + "\n"
                    tmp_m = manifest_path.parent / f"{manifest_path.name}.{os.getpid()}.tmp"
                    try:
                        with tmp_m.open("w", encoding="utf-8") as fh:
                            fh.write(text)
                            fh.flush()
                            os.fsync(fh.fileno())
                        os.replace(str(tmp_m), str(manifest_path))
                    finally:
                        with contextlib.suppress(OSError):
                            tmp_m.unlink()
            except (OSError, ValueError):
                pass
    return updated
