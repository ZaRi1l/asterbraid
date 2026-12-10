"""Development/product state separation check (design M0-STRATEGY section 5.3). Read-only."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

from fixture import Fixture, common_dir, git, is_within, norm


@dataclass
class DevSnapshot:
    dev_root: str
    status: str
    worktrees: str
    state_sha256: str | None
    head: str
    branch: str
    ignore_prefixes: list[str] = field(default_factory=list)

    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False)

    @classmethod
    def from_json(cls, text: str) -> "DevSnapshot":
        return cls(**json.loads(text))


def _sha256(path: Path) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except FileNotFoundError:
        return None


def _status(dev_root: Path, ignore_prefixes: list[str]) -> str:
    lines = git("-C", str(dev_root), "status", "--porcelain", "--untracked-files=all").splitlines()
    kept = [ln for ln in lines if not any(ln[3:].replace("\\", "/").startswith(p) for p in ignore_prefixes)]
    return "\n".join(sorted(kept))


def snapshot_dev(dev_root: Path, *, ignore_prefixes: list[str] | None = None) -> DevSnapshot:
    """`ignore_prefixes`: repo-relative paths (forward slashes) whose status lines are not compared,
    e.g. the evidence folder this run writes into."""
    dev_root = Path(dev_root).resolve()
    ignore = list(ignore_prefixes or [])
    state = common_dir(dev_root) / "claude-auto" / "state.json"
    return DevSnapshot(
        dev_root=str(dev_root),
        status=_status(dev_root, ignore),
        worktrees=git("-C", str(dev_root), "worktree", "list", "--porcelain"),
        state_sha256=_sha256(state),
        head=git("-C", str(dev_root), "rev-parse", "HEAD").strip(),
        branch=git("-C", str(dev_root), "rev-parse", "--abbrev-ref", "HEAD").strip(),
        ignore_prefixes=ignore,
    )


def check_dev_unchanged(before: DevSnapshot) -> list[str]:
    after = snapshot_dev(Path(before.dev_root), ignore_prefixes=before.ignore_prefixes)
    changed = []
    if after.status != before.status:
        changed.append("git status --porcelain changed")
    if after.worktrees != before.worktrees:
        changed.append("git worktree list changed")
    if after.state_sha256 != before.state_sha256:
        changed.append("claude-auto/state.json sha256 changed")
    if after.head != before.head:
        changed.append(f"HEAD changed {before.head[:12]} -> {after.head[:12]}")
    if after.branch != before.branch:
        changed.append(f"branch changed {before.branch} -> {after.branch}")
    return changed


def check_fixture_isolated(fx: Fixture) -> list[str]:
    """Item 5: the fixture repository and worktree resolve to a common dir inside the run folder."""
    problems = []
    for path in (fx.repo, fx.worktree):
        cd = common_dir(path)
        if not is_within(cd, fx.run_dir):
            problems.append(f"common dir of {path} is outside the run folder: {cd}")
        elif norm(cd) != norm(fx.repo / ".git"):
            problems.append(f"common dir of {path} is not the fixture repo/.git: {cd}")
    return problems
