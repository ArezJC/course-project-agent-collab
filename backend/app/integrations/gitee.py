"""Gitee 专属部署身份。只接受服务端授权核验器，缺少单仓只读证明时关闭。"""
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, time
from typing import Callable, ClassVar

from app.integrations.github import GitHub, RemoteError, run


@dataclass(frozen=True)
class Grant:
    repository: str
    public_key: bytes
    read_only: bool
    single_repository: bool
    expires_at: float


@dataclass(frozen=True)
class Gitee(GitHub):
    """核验器按部署公钥查平台授权，每次读取远端前重新核验。"""

    platform: ClassVar[str] = "GITEE"
    verify: Callable[[bytes], Grant | None] = field(repr=False)

    @property
    def url(self) -> str:
        return f"git@gitee.com:{self.repository}.git"

    def _authorize(self, cwd: Path, deadline: float) -> None:

        key = run(["ssh-keygen", "-y", "-P", "", "-f", str(self.identity)],
                  cwd, self.ssh, deadline, limit=8192)
        public = b" ".join(key.split()[:2])
        try:
            grant = self.verify(public)
        except (OSError, TimeoutError):
            raise RemoteError from None
        if (not public or not grant or grant.public_key != public or grant.repository != self.repository
                or grant.read_only is not True or grant.single_repository is not True
                or not time() < grant.expires_at <= time() + 300):
            raise RemoteError

    def refs(self) -> tuple[str, dict[str, str]]:
        with TemporaryDirectory() as tmp:
            end = monotonic() + 25
            self._authorize(Path(tmp), end)
            return self._refs(Path(tmp), end)

    def _fetch(self, cwd: Path, ref: str, sha: str, deadline: float) -> None:
        self._authorize(cwd, deadline)
        super()._fetch(cwd, ref, sha, deadline)
