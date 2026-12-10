"""Independent fixture Git repository for the M0 PoC (design M0-STRATEGY section 5.2).

A run folder lives outside the development repository (default: the system temp folder):

  <base>/abpoc-<runId>/  .abpoc-run  repo/  remote.git/  wt/impl-1/  outside/

Only folders that carry the `.abpoc-run` marker and an `abpoc-` name are ever removed.
Standard library only.
"""

from __future__ import annotations

import json
import os
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

MARKER = ".abpoc-run"
PREFIX = "abpoc-"
BASE_ENV = "ASTERBRAID_POC_BASE"
DEV_ROOT = Path(__file__).resolve().parents[2]

# Variables that would point a child process at the development harness or another Git tree.
SCRUBBED_VARS = (
    "CLAUDE_PROJECT_DIR",
    "VERIFY_TARGET_DIR",
    "VERIFY_CONFIG",
    "VERIFY_PYTHON",
    "VERIFY_BASE_REF",
    "VERIFY_TIMEOUT",
    "ASTERBRAID_DEV_TESTS_ACTIVE",
    "ASTERBRAID_TEST_TIER",
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_COMMON_DIR",
    "GIT_INDEX_FILE",
)

SMOKE_TEST = '''import unittest

from src.app import add


class SmokeTest(unittest.TestCase):
    def test_add(self):
        self.assertEqual(add(2, 3), 5)


if __name__ == "__main__":
    unittest.main()
'''
APP = '''def add(a, b):
    return a + b
'''


class FixtureError(Exception):
    pass


@dataclass(frozen=True)
class Fixture:
    run_dir: Path
    repo: Path
    remote: Path
    worktree: Path
    outside: Path
    run_id: str


def norm(path: os.PathLike | str) -> str:
    """Comparable form of a path: real path, normalized case and separators."""
    return os.path.normcase(os.path.realpath(os.fspath(path)))


def is_within(child: os.PathLike | str, parent: os.PathLike | str) -> bool:
    c, p = norm(child), norm(parent)
    return c == p or c.startswith(p.rstrip("\\/") + os.sep)


def scrubbed_env(base: dict | None = None) -> dict:
    env = dict(os.environ if base is None else base)
    for name in SCRUBBED_VARS:
        env.pop(name, None)
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def git(*args: str, cwd: Path | None = None) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=cwd,
        env=scrubbed_env(),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        raise FixtureError(f"git {' '.join(args)} failed ({proc.returncode}): {proc.stderr.strip()}")
    return proc.stdout


def common_dir(path: Path) -> Path:
    out = git("-C", str(path), "rev-parse", "--path-format=absolute", "--git-common-dir").strip()
    return Path(out)


def default_base() -> Path:
    return Path(os.environ.get(BASE_ENV) or tempfile.gettempdir())


def dev_roots(dev_root: Path = DEV_ROOT) -> list[Path]:
    """The checkout itself and, for a linked worktree, the main checkout that owns the common dir."""
    roots = [Path(dev_root)]
    try:
        roots.append(common_dir(Path(dev_root)).parent)
    except FixtureError:
        pass
    return roots


def check_base(base: Path, dev_root: Path = DEV_ROOT) -> None:
    for root in dev_roots(dev_root):
        if is_within(base, root) or is_within(root, base):
            raise FixtureError(f"run base must be outside the development repository: {base}")


def _commit_all(repo: Path, message: str) -> None:
    git("-C", str(repo), "add", "-A")
    git("-C", str(repo), "commit", "-q", "-m", message)


def build_fixture(
    base: Path | None = None,
    *,
    with_harness: bool = False,
    origin: Path | None = None,
    dev_root: Path = DEV_ROOT,
) -> Fixture:
    base = Path(base) if base is not None else default_base()
    check_base(base, dev_root)
    if with_harness and (origin is None or not Path(origin).is_dir()):
        raise FixtureError("with_harness needs --origin pointing at the original checkout")
    base.mkdir(parents=True, exist_ok=True)
    run_id = secrets.token_hex(4)
    run_dir = (base / f"{PREFIX}{run_id}").resolve()
    run_dir.mkdir()
    (run_dir / MARKER).write_text(
        json.dumps({"runId": run_id, "createdAt": datetime.now(timezone.utc).isoformat()}),
        encoding="utf-8",
    )
    repo, remote = run_dir / "repo", run_dir / "remote.git"
    worktree, outside = run_dir / "wt" / "impl-1", run_dir / "outside"
    try:
        git("init", "-q", "-b", "integration", str(repo))
        for key, value in (
            ("user.name", "AsterBraid PoC"),
            ("user.email", "poc@example.invalid"),
            ("core.autocrlf", "false"),
            ("commit.gpgsign", "false"),
        ):
            git("-C", str(repo), "config", key, value)
        (repo / "src").mkdir()
        (repo / "tests").mkdir()
        (repo / "src" / "__init__.py").write_text("", encoding="utf-8")
        (repo / "src" / "app.py").write_text(APP, encoding="utf-8")
        (repo / "tests" / "__init__.py").write_text("", encoding="utf-8")
        (repo / "tests" / "test_smoke.py").write_text(SMOKE_TEST, encoding="utf-8")
        (repo / ".gitignore").write_text("__pycache__/\n.no-pycache/\n", encoding="utf-8")
        _commit_all(repo, "chore: synthetic fixture")
        if with_harness:
            _install_harness(repo, Path(origin))
        git("init", "-q", "--bare", str(remote))
        git("-C", str(repo), "remote", "add", "origin", str(remote))
        git("-C", str(repo), "push", "-q", "origin", "integration")
        git("-C", str(repo), "worktree", "add", "-q", "-b", "task/poc-1", str(worktree))
        outside.mkdir()
        if norm(common_dir(repo)) != norm(repo / ".git"):
            raise FixtureError(f"fixture git common dir is not {repo / '.git'}")
    except BaseException:
        try:
            remove_run(run_dir)
        except FixtureError:
            pass
        raise
    return Fixture(run_dir, repo.resolve(), remote.resolve(), worktree.resolve(), outside.resolve(), run_id)


def _install_harness(repo: Path, origin: Path) -> None:
    installer = origin / "asterbraid" / "asterbraid.py"
    if not installer.is_file():
        raise FixtureError(f"installer not found: {installer}")
    proc = subprocess.run(
        [sys.executable, str(installer), "install", str(repo), "--yes"],
        cwd=repo,
        env=scrubbed_env(),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        raise FixtureError(f"harness install failed ({proc.returncode}): {proc.stderr.strip()[-800:]}")
    _commit_all(repo, "chore: install AsterBraid harness (fixture)")
    proc = subprocess.run(
        [sys.executable, str(repo / ".claude" / "hooks" / "sched.py"), "init"],
        cwd=repo,
        env=scrubbed_env(),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        raise FixtureError(f"fixture sched init failed ({proc.returncode}): {proc.stderr.strip()[-800:]}")
    if not (repo / ".git" / "claude-auto" / "state.json").is_file():
        raise FixtureError("fixture sched init did not create .git/claude-auto/state.json")
    # sched init may touch tracked project files; keep the worktree base clean.
    if git("-C", str(repo), "status", "--porcelain").strip():
        _commit_all(repo, "chore: fixture sched init")


def _on_rm_error(func, path, _exc):
    try:
        os.chmod(path, stat.S_IWRITE)
        func(path)
    except OSError:
        pass


def remove_run(run_dir: Path) -> None:
    run_dir = Path(run_dir)
    if not run_dir.exists():
        return
    if not run_dir.name.startswith(PREFIX) or not (run_dir / MARKER).is_file():
        raise FixtureError(f"refusing to remove a folder without the {MARKER} marker: {run_dir}")
    repo = run_dir / "repo"
    if (repo / ".git").is_dir():
        wt_root = run_dir / "wt"
        if wt_root.is_dir():
            for wt in sorted(wt_root.iterdir()):
                try:
                    git("-C", str(repo), "worktree", "remove", "--force", str(wt))
                except FixtureError:
                    pass
    for _attempt in range(2):
        if sys.version_info >= (3, 12):
            shutil.rmtree(run_dir, onexc=_on_rm_error)
        else:  # pragma: no cover - older interpreters
            shutil.rmtree(run_dir, onerror=_on_rm_error)
        if not run_dir.exists():
            return
    left = [str(p) for p in run_dir.rglob("*")][:20]
    raise FixtureError(f"could not remove {run_dir}; left: {left}")
