"""AsterBraid agy worktree adapter (N-DESIGN 2026-12-10-1645 §5.9).

  worktree.py ensure ID [--adopt PATH]

Gives an IMPLEMENTING task a git worktree at <main>/.claude/worktrees/agy-<ID> on branch agy/<ID>, or
reuses / adopts an existing one (for example a worktree Claude made). Agents call it through
`ab.py worktree ensure ID`.

Side effects are limited to `git worktree add` (and the new branch it creates). It never calls a Core
command that changes state (Core records worktree and branch at `submit`), never deletes anything,
and is idempotent: a second call reports the same worktree with created=false.

Refusals: stderr `[worktree] 거부: <사유>`, exit 2. Success: one JSON line on stdout.
Python 3.8 compatible, standard library only.
"""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

TOOL = "worktree"
DONE_STATES = ("COMPLETED", "CANCELLED")
GIT_LOCATION_VARS = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY",
                     "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_NAMESPACE", "GIT_PREFIX")


class Refused(Exception):
    pass


def _norm(path) -> str:
    return os.path.normcase(os.path.normpath(str(path)))


def _env() -> dict:
    env = dict(os.environ)
    for key in list(env):
        if key.upper() in GIT_LOCATION_VARS:
            del env[key]
    return env


def git(cwd, *args, check=True):
    """stdout of git (stripped). check=False returns None on a non-zero exit instead of refusing."""
    try:
        proc = subprocess.run(["git", "-C", str(cwd)] + list(args), stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=_env(), timeout=60)
    except (OSError, subprocess.SubprocessError) as e:
        raise Refused("git 실패: {}".format(type(e).__name__))
    if proc.returncode != 0:
        if not check:
            return None
        first = (proc.stderr.decode("utf-8", "replace").strip().splitlines() or [""])[0]
        raise Refused("git 실패: {}".format(first[:300]))
    return proc.stdout.decode("utf-8", "replace").strip()


def main_root(cwd: Path) -> Path:
    try:
        common = git(cwd, "rev-parse", "--path-format=absolute", "--git-common-dir")
    except Refused:
        raise Refused("AsterBraid 저장소(메인 .git)를 찾지 못했다")
    common_path = Path(common)
    if common_path.name != ".git":
        raise Refused("AsterBraid 저장소(메인 .git)를 찾지 못했다")
    return common_path.parent


def core_status(main: Path) -> dict:
    sched = main / ".claude" / "hooks" / "sched.py"
    try:
        proc = subprocess.run([sys.executable, str(sched), "status", "--json"], cwd=str(main), env=_env(),
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
        data = json.loads(proc.stdout.decode("utf-8")) if proc.returncode == 0 else None
    except (OSError, subprocess.SubprocessError, ValueError):
        data = None
    if not isinstance(data, dict) or not isinstance(data.get("tasks"), list):
        raise Refused("상태를 읽지 못했다")
    return data


def worktrees(main: Path) -> list:
    """[(path, branch or None if detached/bare)] from `git worktree list --porcelain -z`. First = main."""
    out = []
    raw = git(main, "worktree", "list", "--porcelain", "-z")
    path, branch = None, None
    for field in raw.split("\0") + [""]:
        if field == "":
            if path is not None:
                out.append((path, branch))
            path, branch = None, None
        elif field.startswith("worktree "):
            path = field[len("worktree "):]
        elif field.startswith("branch "):
            ref = field[len("branch "):]
            branch = ref[len("refs/heads/"):] if ref.startswith("refs/heads/") else ref
    return out


def local_branch_exists(main: Path, branch: str) -> bool:
    return git(main, "rev-parse", "--verify", "--quiet", "refs/heads/" + branch, check=False) is not None


def ensure(task_id: str, adopt, cwd: Path) -> dict:
    main = main_root(cwd)
    status = core_status(main)
    tasks = [t for t in status["tasks"] if isinstance(t, dict)]
    task = next((t for t in tasks if t.get("id") == task_id), None)
    if task is None:
        raise Refused("작업이 없다: {}".format(task_id))
    if task.get("state") != "IMPLEMENTING":
        raise Refused("구현 배정(start --pool implement) 뒤에 만든다: {}".format(task.get("state")))
    integ = status.get("integration_branch")
    wts = worktrees(main)
    forbidden = {integ, "main", "master", "HEAD"}
    if wts and wts[0][1]:
        forbidden.add(wts[0][1])
    by_path = {_norm(p): (p, b) for p, b in wts}
    active = {_norm(t["worktree"]) for t in tasks
              if t.get("id") != task_id and t.get("state") not in DONE_STATES and isinstance(t.get("worktree"), str)}
    pool = _norm(main / ".claude" / "worktrees") + os.sep
    new_path = main / ".claude" / "worktrees" / ("agy-" + task_id)
    base = task.get("base") if isinstance(task.get("base"), str) else None

    def result(path, branch, created, base_sha):
        return {"id": task_id, "worktree": str(Path(path)), "branch": branch, "base": base_sha, "created": created}

    def usable(branch) -> bool:
        return bool(branch) and branch not in forbidden

    # 1. adopt an existing worktree
    if adopt is not None:
        want = _norm(os.path.abspath(adopt))
        if want not in by_path:
            raise Refused("git worktree가 아니다: {}".format(adopt))
        if not want.startswith(pool):
            raise Refused("이어받을 worktree는 .claude/worktrees/ 아래여야 한다: {}".format(adopt))
        path, branch = by_path[want]
        if not usable(branch):
            raise Refused("작업 브랜치가 아니다(통합·보호 브랜치이거나 detached): {}".format(branch or "detached"))
        if want in active:
            raise Refused("다른 진행 중 작업의 worktree다: {}".format(adopt))
        return result(path, branch, False, base)

    # 2. the worktree Core already recorded
    if isinstance(task.get("worktree"), str) and _norm(task["worktree"]) in by_path:
        path, branch = by_path[_norm(task["worktree"])]
        if usable(branch):
            return result(path, branch, False, base)

    # 3./4. an existing branch: reuse its worktree or check it out in a new one
    for branch in (task.get("branch"), "agy/" + task_id):
        if not isinstance(branch, str) or not usable(branch) or not local_branch_exists(main, branch):
            continue
        for path, b in wts:
            if b == branch:
                if _norm(path) in active:
                    raise Refused("브랜치 {}는 다른 진행 중 작업의 worktree에 있다: {}".format(branch, path))
                return result(path, branch, False, base)
        check_new_path(new_path, by_path)
        git(main, "worktree", "add", str(new_path), branch)
        return result(new_path, branch, True, base)

    # 5. a new branch agy/<ID> from the task base (or the integration branch)
    start = base or integ
    if not isinstance(start, str) or not start:
        raise Refused("시작 커밋을 정하지 못했다(작업 base·통합 브랜치 없음)")
    check_new_path(new_path, by_path)
    start_sha = git(main, "rev-parse", "--verify", start + "^{commit}")
    git(main, "worktree", "add", "-b", "agy/" + task_id, str(new_path), start_sha)
    return result(new_path, "agy/" + task_id, True, start_sha)


def check_new_path(path: Path, by_path: dict) -> None:
    if os.path.lexists(str(path)) and _norm(path) not in by_path:
        raise Refused("경로가 이미 있다(git worktree가 아님): {}. 사용자가 확인해 지운다".format(path))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="worktree.py", allow_abbrev=False, description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd")
    sub.required = True
    en = sub.add_parser("ensure", allow_abbrev=False)
    en.add_argument("id")
    en.add_argument("--adopt")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return e.code if isinstance(e.code, int) else 2
    try:
        out = ensure(a.id, a.adopt, Path.cwd())
    except Refused as e:
        print("[{}] 거부: {}".format(TOOL, e), file=sys.stderr)
        return 2
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    for _stream in (sys.stdout, sys.stderr):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    sys.exit(main())
