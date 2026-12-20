"""sched 저장 계층: 오류, 시각, git 실행(시간 제한), 설정, 잠금, 원자적 기록. 다른 sched 모듈에 기대지 않는다."""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import verify  # noqa: E402  (git 실행기 재사용)
HOOKS = Path(__file__).resolve().parent
CONFIG_PATH = HOOKS / "auto.config.json"
DEFAULT_CONFIG = {
    "protected_branches": ["main", "master"],
    "slots": {"research": 2, "design": 1, "preview": 2, "implement": 3, "verify": 2},
    "max_retries": 3,
    "verifiers_by_risk": {"low": 1, "medium": 1, "high": 2},
    "profiles": {
        "fast": {"research": False, "design": False, "verifiers": 1},
        "standard": {"research": False, "design": False, "verifiers": 1},
        "research": {"research": True, "design": False, "verifiers": 1},
        "deep": {"research": True, "design": True, "verifiers": 2},
    },
    "integration_lock_stale_s": 7200,
    "verify_assignment": True,  # asterbraid 추가(e2e5): `start --pool verify`로 배정된 verifier의 증거만 센다
    "design_review": "deep",  # asterbraid 추가(5-19): off | deep(deep 설계는 검토 PASS 뒤 구현) | ask(deep마다 사용자에게 묻는다)
}
# e2e6 E6-7: 상태 파일을 쓴 sched의 엔진 버전. 상태 모양·규칙을 바꾸면 올린다. 더 새 엔진이 쓴 상태는 옛 sched가 고치지 않는다
ENGINE = 3  # M1-OWN(AB-030): owner·호출자 확인을 모르는 옛 sched가 이 상태를 쓰지 않게 한다
GIT_TIMEOUT_S = 100  # 상태 잠금을 오래된 것으로 보는 120초보다 짧게. git이 멈춰도 잠금을 쥔 채 기다리지 않는다


class Refused(Exception):
    pass


class Busy(Exception):
    pass


def now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


HELD_LOCKS: set = set()  # 이 프로세스가 쥔 잠금. git을 부를 때마다 갱신해 오래된 잠금으로 치워지지 않게 한다


def run_git(cwd: Path, *args: str) -> tuple[int, str]:
    for lock in HELD_LOCKS:
        with contextlib.suppress(OSError):
            os.utime(str(lock))
    try:
        p = subprocess.run([verify.GIT, "-C", str(cwd), *args], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=GIT_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        raise Refused(f"git {' '.join(args)} 명령이 {GIT_TIMEOUT_S}초 시간 제한을 넘었다. 다른 git 작업·잠긴 파일을 확인하고 다시 실행한다")
    return p.returncode, (p.stdout if p.returncode == 0 else p.stdout + p.stderr).strip()


def git(cwd: Path, *args: str) -> str:
    code, out = run_git(cwd, *args)
    if code != 0:
        raise Refused(f"git {' '.join(args)} 실패: {out}")
    return out


def main_root(cwd: Path | None = None) -> Path:
    """어느 worktree에서 불러도 메인 체크아웃 경로를 돌려준다."""
    common = git(cwd or Path.cwd(), "rev-parse", "--path-format=absolute", "--git-common-dir")
    return Path(common).parent


def state_dir(root: Path) -> Path:
    return Path(git(root, "rev-parse", "--path-format=absolute", "--git-common-dir")) / "claude-auto"


def config() -> dict:
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    if CONFIG_PATH.exists():
        for key, value in json.loads(CONFIG_PATH.read_text(encoding="utf-8")).items():
            if key.startswith("_"):
                continue
            if key not in cfg:
                raise Refused(f"auto.config.json에 모르는 키: {key}")
            if isinstance(cfg[key], dict):
                cfg[key].update(value)
            else:
                cfg[key] = value
    return cfg


def lock_owner_may_be_alive(path: Path) -> bool:
    """통합 잠금은 PID가 종료됐다고 확인된 경우에만 회수한다."""
    try:
        pid = int(path.read_text(encoding="utf-8").split()[0])
        if not 0 < pid <= 0x7fffffff:
            return True
    except (OSError, ValueError, IndexError):
        return True
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
        kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
        kernel.WaitForSingleObject.restype = wintypes.DWORD
        handle = kernel.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
        if not handle:
            return ctypes.get_last_error() != 87  # ERROR_INVALID_PARAMETER: PID가 없다
        try:
            return kernel.WaitForSingleObject(handle, 0) != 0  # WAIT_OBJECT_0: 종료
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(pid, 0)  # 신호를 보내지 않고 존재 여부만 확인한다
    except ProcessLookupError:
        return False
    except OSError:
        pass
    return True


class FileLock:
    """O_EXCL 잠금 파일. 통합 잠금의 만료는 소유자 종료도 확인한다."""

    def __init__(self, path: Path, timeout: float, stale: float):
        self.path, self.timeout, self.stale = path, timeout, stale
        self.token = ""

    def acquire(self) -> None:
        deadline = time.time() + self.timeout
        no_file_perm_errors = 0
        while True:
            try:
                fd = os.open(str(self.path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                self.token = f"{os.getpid()} {now()} {os.urandom(4).hex()}"
                os.write(fd, self.token.encode())
                os.close(fd)
                HELD_LOCKS.add(self.path)
                return
            except FileExistsError:
                no_file_perm_errors = 0
                try:
                    if (time.time() - self.path.stat().st_mtime > self.stale
                            and (self.path.name != "integrate.lock" or not lock_owner_may_be_alive(self.path))):
                        os.unlink(str(self.path))
                        continue
                except OSError:
                    pass
                if time.time() >= deadline:
                    raise Busy(str(self.path))
                time.sleep(0.05)
            except PermissionError:  # Windows는 지워지는 중인 파일에도 PermissionError를 낸다; 단 파일 자체가 없으면 디렉터리 쓰기 권한 거부(샌드박스 등)
                if not self.path.exists():
                    no_file_perm_errors += 1
                    if no_file_perm_errors >= 5:
                        raise Refused(f"상태 폴더 쓰기 권한이 거부됐다({self.path.parent}). 샌드박스 밖에서 실행하거나 권한을 확인한다")
                else:
                    no_file_perm_errors = 0
                if time.time() >= deadline:
                    raise Busy(str(self.path))
                time.sleep(0.05)

    def release(self) -> None:
        """stale로 치워져 다른 프로세스가 잡은 잠금은 지우지 않는다."""
        HELD_LOCKS.discard(self.path)
        with contextlib.suppress(OSError):
            if self.path.read_text(encoding="utf-8") == self.token:
                os.unlink(str(self.path))

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, *exc):
        self.release()


def atomic_write_text(path: Path, text: str) -> None:
    tmp = path.parent / f"{path.name}.{os.getpid()}.tmp"
    try:
        with tmp.open("w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        for attempt in range(40):  # Windows: 백신 등이 파일을 잠깐 잡고 있으면 교체가 거부된다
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


def atomic_write(path: Path, data, indent=1) -> None:
    atomic_write_text(path, json.dumps(data, ensure_ascii=False, indent=indent))
