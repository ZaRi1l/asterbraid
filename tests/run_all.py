#!/usr/bin/env python3
"""Development full-test runner (standard library only).

Runs every suite that tests/suites.json marks as required for the current stage and prints one
result line at the end:

  DEV-TESTS PASS     exit 0  all required suites ran, all exited 0, at least one test ran
  DEV-TESTS FAIL     exit 1  a suite failed, or a suite (or the whole run) ran no tests
  DEV-TESTS BLOCKED  exit 2  suites file missing/invalid, no required suite, a required tool or
                             path is missing, or a recursive run; a test result would be meaningless

suites.json:
  {"stage": "M0", "stage_order": ["M0", "M1", ...],
   "suites": [{"name": str,
               "command": [str, ...],          # "{python}" -> this interpreter; cwd is the root
               "required_from": "M0",          # optional, default: first stage in stage_order
               "requires": ["relative/path"],  # optional, must exist under the root (else BLOCKED)
               "count_pattern": "regex"}]}     # optional, group 1 = tests run (last match counts)

Suite output is echoed indented, so a child can never print a line that starts with the marker.
Usage: python tests/run_all.py [--suites FILE] [--root DIR]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_SUITES = HERE / "suites.json"
DEFAULT_ROOT = HERE.parent
GUARD_ENV = "ASTERBRAID_DEV_TESTS_ACTIVE"
SUITE_KEYS = {"name", "command", "required_from", "requires", "count_pattern"}
CODES = {"PASS": 0, "FAIL": 1, "BLOCKED": 2}


class ConfigError(Exception):
    pass


def load_suites(path: Path) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise ConfigError(f"cannot read suites file {path}: {e}") from e
    if not isinstance(data, dict):
        raise ConfigError("suites file must be a JSON object")
    order, stage, suites = data.get("stage_order"), data.get("stage"), data.get("suites")
    if not isinstance(order, list) or not order or not all(isinstance(s, str) for s in order):
        raise ConfigError("stage_order must be a non-empty list of strings")
    if stage not in order:
        raise ConfigError(f"stage {stage!r} is not in stage_order")
    if not isinstance(suites, list):
        raise ConfigError("suites must be a list")
    for suite in suites:
        if not isinstance(suite, dict) or not isinstance(suite.get("name"), str):
            raise ConfigError(f"each suite needs a 'name': {suite!r}")
        name = suite["name"]
        unknown = set(suite) - SUITE_KEYS
        if unknown:
            raise ConfigError(f"suite {name}: unknown keys {sorted(unknown)}")
        cmd = suite.get("command")
        if not isinstance(cmd, list) or not cmd or not all(isinstance(p, str) for p in cmd):
            raise ConfigError(f"suite {name}: command must be a non-empty list of strings")
        if suite.get("required_from", order[0]) not in order:
            raise ConfigError(f"suite {name}: required_from {suite['required_from']!r} is not in stage_order")
        req = suite.get("requires", [])
        if not isinstance(req, list) or not all(isinstance(p, str) for p in req):
            raise ConfigError(f"suite {name}: requires must be a list of strings")
        if "count_pattern" in suite:
            try:
                re.compile(suite["count_pattern"])
            except (re.error, TypeError) as e:
                raise ConfigError(f"suite {name}: bad count_pattern: {e}") from e
    return data


def is_required(cfg: dict, suite: dict) -> bool:
    order = cfg["stage_order"]
    return order.index(suite.get("required_from", order[0])) <= order.index(cfg["stage"])


def required_suites(cfg: dict) -> list[dict]:
    return [s for s in cfg["suites"] if is_required(cfg, s)]


def resolve_command(template: list[str], root: Path) -> tuple[list[str], str | None]:
    """Expand {python} and resolve the executable (Windows needs npm.cmd etc. resolved).
    Returns (command, problem)."""
    cmd = [part.replace("{python}", sys.executable) for part in template]
    exe = cmd[0]
    found = shutil.which(exe)
    if found:
        cmd[0] = found
    elif not (Path(exe).is_file() or (root / exe).is_file()):
        return cmd, f"executable not found: {exe}"
    return cmd, None


def indent(text: str) -> str:
    return "".join(f"    | {line}\n" for line in text.splitlines())


def run_suite(suite: dict, root: Path, out) -> tuple[str, int]:
    """Returns (status, tests run) for one required suite and prints its report."""
    name = suite["name"]
    missing = [p for p in suite.get("requires", []) if not (root / p).exists()]
    cmd, problem = resolve_command(suite["command"], root)
    shown = " ".join(cmd)
    if missing or problem:
        why = problem or f"required path missing: {', '.join(missing)}"
        print(f"suite {name}: BLOCKED ({why}) command={shown}", file=out)
        return "BLOCKED", 0
    env = {**os.environ, GUARD_ENV: "1", "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
    print(f"suite {name}: running {shown}", file=out, flush=True)
    started = time.monotonic()
    try:
        proc = subprocess.run(cmd, cwd=root, env=env, stdin=subprocess.DEVNULL, capture_output=True,
                              text=True, encoding="utf-8", errors="replace")
    except OSError as e:
        print(f"suite {name}: BLOCKED (cannot start: {e}) command={shown}", file=out)
        return "BLOCKED", 0
    elapsed = time.monotonic() - started
    output = proc.stdout + proc.stderr
    out.write(indent(output))
    status, tests, note = ("PASS" if proc.returncode == 0 else "FAIL"), 0, ""
    if "count_pattern" in suite:
        found = re.findall(suite["count_pattern"], output, re.M)
        tests = int(found[-1]) if found else 0
        if not found:
            status, note = "FAIL", " (test count line not found)"
        elif tests == 0:
            status, note = "FAIL", " (no tests ran)"
    count = str(tests) if "count_pattern" in suite else "n/a"
    print(f"suite {name}: {status}{note} command={shown} exit={proc.returncode} tests={count} "
          f"time={elapsed:.2f}s", file=out)
    return status, tests


def run(suites_path: Path, root: Path, out) -> int:
    started = time.monotonic()

    def finish(status: str, detail: str) -> int:
        print(f"DEV-TESTS {status} ({detail}; {time.monotonic() - started:.2f}s)", file=out, flush=True)
        return CODES[status]

    try:
        cfg = load_suites(suites_path)
    except ConfigError as e:
        print(f"error: {e}", file=out)
        return finish("BLOCKED", "invalid suites file")
    required = required_suites(cfg)
    print(f"stage {cfg['stage']}: {len(required)} required suite(s) from {suites_path}", file=out)
    for suite in cfg["suites"]:
        if not is_required(cfg, suite):
            print(f"suite {suite['name']}: not required until {suite['required_from']}", file=out)
    if not required:
        return finish("BLOCKED", f"no required suite for stage {cfg['stage']}")

    results = [(s["name"], *run_suite(s, Path(root), out)) for s in required]
    total = sum(tests for _, _, tests in results)
    summary = ", ".join(f"{name}={status}" for name, status, _ in results)
    if any(status == "BLOCKED" for _, status, _ in results):
        return finish("BLOCKED", summary)
    if any(status == "FAIL" for _, status, _ in results):
        return finish("FAIL", summary)
    if total < 1:
        return finish("FAIL", f"{summary}; no tests ran")
    return finish("PASS", f"{summary}; tests={total}")


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    parser = argparse.ArgumentParser(description="Run the required development test suites.")
    parser.add_argument("--suites", type=Path, default=None, help="suites file (default: tests/suites.json)")
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT, help="working directory for suites")
    args = parser.parse_args(argv)
    if args.suites is None and os.environ.get(GUARD_ENV):
        # The default suites run tests/, which test this runner; starting them again would recurse.
        print(f"error: recursive run of the default suites ({GUARD_ENV} is set)")
        print("DEV-TESTS BLOCKED (recursive run)", flush=True)
        return CODES["BLOCKED"]
    return run(args.suites or DEFAULT_SUITES, args.root.resolve(), sys.stdout)


if __name__ == "__main__":
    sys.exit(main())
