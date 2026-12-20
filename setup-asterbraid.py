#!/usr/bin/env python3
"""AsterBraid 설치 마법사: 프로젝트 폴더에 AsterBraid를 넣는다(새 프로젝트, 진행 중 프로젝트 모두).

  uv run --no-project python <AsterBraid>/setup-asterbraid.py
  uv run --no-project python <AsterBraid>/setup-asterbraid.py --target PATH [--agy|--no-agy] [--web|--no-web] [--yes]

--yes는 이 마법사의 질문만 건너뛴다(브랜치 전환·git init·update는 '예', agy·web은 옵션이 없으면 '아니오').
--yes면 asterbraid.py에도 --yes를 넘기고, 아니면 asterbraid.py가 직접 적용 여부를 묻는다.
실제 설치는 asterbraid/asterbraid.py, integrations/agy/install.py, integrations/web/launcher.py가 한다(부르기만 한다).
기존 파일을 지우거나 덮지 않고, 커밋·push하지 않는다.
종료 코드: 0 완료, 1 중단(사용자가 거절했거나 설치 단계 실패), 2 거부(아무것도 하지 않았다).
표준 라이브러리만 쓴다.
"""

from __future__ import annotations

import argparse
import os
import stat
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent
ASTERBRAID_PY = REPO / "asterbraid" / "asterbraid.py"
AGY_INSTALL = REPO / "integrations" / "agy" / "install.py"
WEB_LAUNCHER = REPO / "integrations" / "web" / "launcher.py"
TUI_LAUNCHER = REPO / "integrations" / "tui" / "launcher.py"
WEB_SERVER = REPO / "integrations" / "web" / "server.py"
LOCK = ".claude/asterbraid.lock.json"
UNSAFE_CHARS = ('"', "%", "$", "`", "!", "^", "&", "|", "<", ">", "\n", "\r")
GIT_LOCATION_VARS = {"GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY",
                     "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_NAMESPACE", "GIT_PREFIX"}


class Refused(Exception):
    """거부: 아무것도 하지 않고 종료 코드 2."""


class Stopped(Exception):
    """중단: 종료 코드 1."""


def say(msg: str = "") -> None:
    print(msg, flush=True)


def child_env() -> dict:
    return {k: v for k, v in os.environ.items() if k not in GIT_LOCATION_VARS}


def git(cwd: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=str(cwd), env=child_env(), stdin=subprocess.DEVNULL,
                          capture_output=True, text=True, encoding="utf-8", errors="replace")


def git_ok(cwd: Path, *args: str) -> str:
    proc = git(cwd, *args)
    if proc.returncode != 0:
        raise Stopped("git {} 실패: {}".format(" ".join(args), (proc.stderr or proc.stdout).strip()))
    return proc.stdout.strip()


def norm(p) -> str:
    return os.path.normcase(os.path.normpath(str(p)))


def same(a, b) -> bool:
    return norm(a) == norm(b)


def ask(question: str, default: bool, yes: bool) -> bool:
    if yes:
        return default
    hint = "[Y/n]" if default else "[y/N]"
    try:
        answer = input("{} {} ".format(question, hint)).strip().lower()
    except EOFError:
        answer = ""
    if not answer:
        return default
    return answer in ("y", "yes", "ㅛ", "예", "네")


def is_link(p: Path) -> bool:
    """심볼릭 링크 또는 Windows junction(재분석 지점)."""
    try:
        st = os.lstat(str(p))
    except OSError:
        return False
    if stat.S_ISLNK(st.st_mode):
        return True
    attrs = getattr(st, "st_file_attributes", 0)
    return bool(attrs & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400))


def is_template_repo(p: Path) -> bool:
    """원본 템플릿 저장소 모양(harness-templates, 이 저장소): 루트의 asterbraid/ 아래 설치기나 훅이 있다."""
    candidate = p / "asterbraid"
    # 독립적으로 clone한 형제 저장소를 원본 템플릿의 하위 폴더로 오인하지 않는다.
    if (candidate / ".git").exists():
        return False
    return (candidate / "asterbraid.py").exists() or (candidate / ".claude" / "hooks" / "sched.py").exists()


def check_path(raw: str) -> Path:
    """거부 조건(경로만 본다). 절대 경로를 돌려준다."""
    if not raw.strip():
        raise Refused("프로젝트 경로가 비어 있다")
    for ch in UNSAFE_CHARS:
        if ch in raw:
            shown = ch.encode("unicode_escape").decode("ascii") if ch in "\r\n" else ch
            raise Refused("경로에 쓸 수 없는 문자가 있다: {}".format(shown))
    target = Path(os.path.abspath(os.path.expanduser(raw.strip())))
    for p in [target] + list(target.parents):
        if is_link(p):
            raise Refused("경로에 링크나 junction이 있다: {}".format(p))
    if target.parent == target or same(target, target.anchor):
        raise Refused("드라이브 루트에는 설치하지 않는다")
    if same(target, Path.home()):
        raise Refused("홈 폴더 자체에는 설치하지 않는다. 프로젝트 폴더를 고른다")
    repo = norm(REPO)
    t = norm(target)
    if t == repo or t.startswith(repo.rstrip(os.sep) + os.sep) or repo.startswith(t.rstrip(os.sep) + os.sep):
        raise Refused("AsterBraid 저장소 자신이나 그 안·바깥 폴더에는 설치하지 않는다")
    for p in [target] + list(target.parents):
        if is_template_repo(p):
            raise Refused("AsterBraid 원본 템플릿 저장소 안에는 설치하지 않는다: {}".format(p))
    return target


def nearest_existing(p: Path) -> Path:
    while not p.exists() and p.parent != p:
        p = p.parent
    return p


def git_toplevel(p: Path):
    """(toplevel 또는 None, Git 안인가)."""
    proc = git(p, "rev-parse", "--path-format=absolute", "--show-toplevel")
    if proc.returncode == 0 and proc.stdout.strip():
        return Path(proc.stdout.strip()), True
    inside = git(p, "rev-parse", "--git-dir").returncode == 0
    return None, inside


def init_repo(target: Path) -> None:
    git_ok(target, "init", "-b", "main")
    git_ok(target, "switch", "-c", "integration")
    say("git 저장소를 만들고 integration 브랜치로 옮겼다(커밋은 하지 않았다)")


def prepare(target: Path, yes: bool) -> str:
    """프로젝트 종류를 판정하고 Git 준비를 한다. 'install' 또는 'update'를 돌려준다."""
    base = nearest_existing(target)
    if base.exists() and not base.is_dir():
        raise Refused("폴더가 아니다: {}".format(base))
    top, inside = git_toplevel(base)
    if top is None and inside:
        raise Refused("Git 작업 폴더가 아니다(bare 저장소이거나 .git 안): {}".format(base))
    if top is not None and not same(top.resolve(), target):
        raise Refused("Git 저장소의 하위 폴더다. 저장소 루트를 고른다: {}".format(top))

    if top is None:
        if not target.exists() or not any(target.iterdir()):
            say("새 프로젝트: {}".format(target))
            target.mkdir(parents=True, exist_ok=True)
            init_repo(target)
            return "install"
        say("파일이 있지만 Git 저장소가 아니다: {}".format(target))
        if not ask("여기서 git init -b main을 할까? 기존 파일은 커밋하지 않는다.", True, yes):
            raise Stopped("git init을 하지 않아 설치를 멈췄다")
        init_repo(target)
        return "install"

    say("진행 중 Git 프로젝트: {}".format(target))
    git_dir = git_ok(target, "rev-parse", "--path-format=absolute", "--git-dir")
    common = git_ok(target, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if not same(Path(git_dir).resolve(), Path(common).resolve()):
        raise Refused("작업 worktree다. 메인 체크아웃에서 실행한다")
    if git_ok(target, "status", "--porcelain"):
        raise Refused("커밋 안 된 변경이 있다(git status). 커밋하거나 정리한 뒤 다시 실행한다")
    branch = git(target, "symbolic-ref", "--short", "-q", "HEAD").stdout.strip()
    if branch in ("main", "master"):
        if ask("지금 브랜치가 {}다. integration 브랜치로 옮길까?".format(branch), True, yes):
            exists = git(target, "show-ref", "--verify", "--quiet", "refs/heads/integration").returncode == 0
            git_ok(target, "switch", *(["integration"] if exists else ["-c", "integration"]))
            say("integration 브랜치로 옮겼다")
        else:
            say("브랜치는 그대로 둔다. integration 브랜치는 manager가 시작 준비에서 다룬다")
    if (target / LOCK).is_file():
        say("이미 AsterBraid가 설치돼 있다({}). 새 버전 반영은 update를 쓴다".format(LOCK))
        if not ask("install 대신 asterbraid.py update를 부를까?", True, yes):
            raise Stopped("update를 부르지 않았다")
        return "update"
    return "install"


def run_step(name: str, cmd: list, done: list) -> None:
    say("\n== {} ==".format(name))
    code = subprocess.call(cmd, env=child_env())
    if code != 0:
        raise Stopped("{} 실패(종료 코드 {})".format(name, code))
    done.append(name)


def py(script: Path) -> list:
    return [sys.executable, str(script)]


def web_command(target: Path) -> str:
    return 'uv run --no-project python "{}" --project "{}"'.format(WEB_SERVER, target)


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--target", help="프로젝트 폴더(없으면 묻는다)")
    ap.add_argument("--agy", dest="agy", action="store_true", default=None, help="Antigravity(agy) 단독판도 설치")
    ap.add_argument("--no-agy", dest="agy", action="store_false")
    ap.add_argument("--web", dest="web", action="store_true", default=None, help="웹 관제 실행기도 설치")
    ap.add_argument("--no-web", dest="web", action="store_false")
    ap.add_argument("--tui", dest="tui", action="store_true", default=None, help="터미널 관제 실행기(ab-tui)도 설치")
    ap.add_argument("--no-tui", dest="tui", action="store_false")
    ap.add_argument("--yes", "-y", action="store_true", help="마법사 질문을 건너뛰고 asterbraid.py에 --yes를 넘긴다")
    a = ap.parse_args(argv)

    done: list = []
    try:
        raw = a.target
        if raw is None:
            if a.yes:
                raise Refused("--yes에는 --target이 필요하다")
            try:
                raw = input("AsterBraid를 설치할 프로젝트 폴더 경로: ")
            except EOFError:
                raw = ""
        target = check_path(raw)
        mode = prepare(target, a.yes)
        agy = a.agy if a.agy is not None else ask("Antigravity(agy) 단독판도 설치할까?", False, a.yes)
        web = a.web if a.web is not None else ask("웹 관제 실행기도 설치할까?", False, a.yes)

        run_step("asterbraid.py " + mode,
                 py(ASTERBRAID_PY) + [mode, str(target)] + (["--yes"] if a.yes else []), done)
        if not (target / LOCK).is_file():
            raise Stopped("AsterBraid 설치가 적용되지 않았다. 다시 실행해 적용을 고르거나 --yes를 붙인다")
        if agy:
            run_step("agy 설치", py(AGY_INSTALL) + ["install", "--target", str(target)], done)
        web_skipped = False
        if web:
            if WEB_LAUNCHER.is_file():
                run_step("웹 관제 설치", py(WEB_LAUNCHER) + ["install", "--target", str(target)], done)
            else:
                web_skipped = True
                say("\n웹 관제 실행기(integrations/web/launcher.py)가 아직 없어 건너뛴다")
        install_tui = a.tui if a.tui is not None else (agy or web)
        if install_tui and TUI_LAUNCHER.is_file():
            run_step("터미널 관제(ab-tui) 설치", py(TUI_LAUNCHER) + ["install", "--target", str(target)], done)
    except Refused as e:
        print("[setup] 거부: {}".format(e), file=sys.stderr, flush=True)
        return 2
    except Stopped as e:
        print("[setup] 중단: {}".format(e), file=sys.stderr, flush=True)
        if done:
            say("끝난 단계: {}".format(", ".join(done)))
            say("되돌리려면: uv run --no-project python \"{}\" rollback \"{}\"".format(ASTERBRAID_PY, target))
        return 1

    say("\n설치를 마쳤다: {}".format(", ".join(done)))
    say("다음 단계:")
    say('  cd "{}"'.format(target))
    say("  claude --agent manager")
    say("  시작 준비(CLAUDE.md, verify.config.json, sched init)는 manager가 한다")
    if agy:
        say("agy로 쓰려면 .agents\\asterbraid\\ab-agy.cmd (시작 준비는 Claude manager로 먼저 하기를 권한다)")
    if web and not web_skipped:
        say("웹 관제: 위 웹 관제 설치 안내의 명령을 쓴다. 또는 " + web_command(target))
    else:
        say("웹 관제를 켜려면: " + web_command(target))
    return 0


if __name__ == "__main__":
    sys.exit(main())
