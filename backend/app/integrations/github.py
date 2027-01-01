"""仅允许固定 GitHub 主机、单仓部署身份和无工作区的浅读取。"""
import os
import re
import shlex
import signal
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from time import monotonic
from typing import ClassVar

SHA = re.compile("[a-f0-9]{40}")
REPO = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}")


class RemoteError(Exception):
    """远端不可读或只读范围无法确认。"""


class Moved(RemoteError):
    """所选分支不存在或已移动。"""


def valid_branch(name: str) -> bool:
    """保守的引用子集，禁止通配、选项、隐藏段和路径穿越。"""
    return bool(re.fullmatch(r"[\w][\w./-]{0,159}", name) and ".." not in name
                and all(part and not part.startswith(".") and not part.endswith((".", ".lock"))
                        for part in name.split("/")))


def run(args: list[str], cwd: Path, ssh: list[str], deadline: float,
        *, expect: int = 0, limit: int = 1024 * 1024) -> bytes:
    """限制 Git 子进程的文件大小、输出和生命周期，隔离用户 Git 配置。"""
    env = {"PATH": os.defpath, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
           "GIT_TERMINAL_PROMPT": "0", "GIT_ALLOW_PROTOCOL": "ssh",
           "GIT_SSH_COMMAND": shlex.join(ssh), "GIT_SSH_VARIANT": "ssh", "LANG": "C"}
    try:
        with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
            with subprocess.Popen(["prlimit", "--fsize=16777216", "--", *args],
                                  cwd=cwd, stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                                  start_new_session=True, env=env) as proc:
                try:
                    status = proc.wait(timeout=min(24, deadline - monotonic()))
                except subprocess.TimeoutExpired:
                    os.killpg(proc.pid, signal.SIGKILL)
                    raise RemoteError from None
                stream = err if expect else out
                stream.seek(0)
                value = stream.read(limit + 1)
                if status != expect or len(value) > limit:
                    raise RemoteError
                return value
    except OSError:
        raise RemoteError from None


@dataclass(frozen=True)
class GitHub:
    """授权范围由演示启动器指定。只读探测不发送更新指令或对象。"""

    platform: ClassVar[str] = "GITHUB"
    repository: str
    identity: Path

    def __post_init__(self) -> None:
        if not REPO.fullmatch(self.repository) or self.repository.endswith((".git", ".")):
            raise ValueError("请使用 owner/repo")
        if (not self.identity.is_absolute() or not self.identity.is_file()
                or self.identity.is_symlink() or self.identity.stat().st_nlink != 1
                or self.identity.stat().st_uid != os.getuid()
                or self.identity.stat().st_mode & 0o777 != 0o600):
            raise ValueError("需要本机专属部署密钥")

    @property
    def ssh(self) -> list[str]:
        return ["ssh", "-F", os.devnull, "-oBatchMode=yes", "-oIdentitiesOnly=yes",
                "-oStrictHostKeyChecking=yes", "-oConnectTimeout=6", "-i", str(self.identity)]

    @property
    def url(self) -> str:
        return f"git@github.com:{self.repository}.git"

    def refs(self) -> tuple[str, dict[str, str]]:
        """GitHub 必须明确返回单仓身份和只读拒绝，拉取成功本身不足以证明。"""
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            end = monotonic() + 25
            hello = run([*self.ssh, "-T", "git@github.com"], cwd, self.ssh, end, expect=1)
            if not hello.startswith(f"Hi {self.repository}! ".encode()):
                raise RemoteError
            denial = run([*self.ssh, "git@github.com", f"git-receive-pack '{self.repository}.git'"],
                         cwd, self.ssh, end, expect=1)
            if b"The key you are authenticating with has been marked as read only." not in denial:
                raise RemoteError
            return self._refs(cwd, end)

    def _refs(self, cwd: Path, end: float) -> tuple[str, dict[str, str]]:
        data = run(["git", "ls-remote", "--symref", self.url, "HEAD", "refs/heads/*"],
                       cwd, self.ssh, end)
        default, heads = "", {}
        for line in data.decode(errors="replace").splitlines():
            value, _, ref = line.partition("\t")
            if ref == "HEAD" and value.startswith("ref: refs/heads/"):
                default = value.removeprefix("ref: refs/heads/")
            branch = ref.removeprefix("refs/heads/")
            if ref != branch and valid_branch(branch) and SHA.fullmatch(value):
                heads[branch] = value
        if default not in heads:
            raise RemoteError
        return default, heads

    def fetch(self, cwd: Path, branch: str, sha: str, deadline: float) -> None:
        """只取所选分支一层，不检出、不递归、禁用钩子。"""
        if not valid_branch(branch) or not SHA.fullmatch(sha):
            raise RemoteError
        self._fetch(cwd, "refs/heads/" + branch, sha, deadline)

    def fetch_base(self, cwd: Path, sha: str, deadline: float) -> None:
        """只取任务开始时系统记录的完整提交对象。"""
        if not SHA.fullmatch(sha):
            raise RemoteError
        self._fetch(cwd, sha, sha, deadline)

    def _fetch(self, cwd: Path, ref: str, sha: str, deadline: float) -> None:
        git = ["git", "-c", "core.hooksPath=/dev/null", "-c", "fetch.fsckObjects=true"]
        run([*git, "init", "--bare", "--template="], cwd, self.ssh, deadline)
        run([*git, "fetch", "--depth=1", "--no-tags", "--no-recurse-submodules",
             "--no-auto-maintenance", self.url, ref], cwd, self.ssh, deadline)
        actual = run([*git, "rev-parse", "--verify", "FETCH_HEAD^{commit}"], cwd, self.ssh, deadline)
        if actual.strip() != sha.encode():
            raise Moved
