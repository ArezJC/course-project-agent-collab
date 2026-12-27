"""临时裸仓只写对象，无外部网络、工作树、分支或用户配置变更。"""
import os
import subprocess
from pathlib import Path


def tree(path: Path, data: bytes = b"SELECT 1;\n", mode: str = "100644",
         name: str = "sample.sql") -> str:
    def git(*args: str, raw: bytes = b"") -> str:
        env = {"PATH": os.defpath, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}
        return subprocess.check_output(["git", *args], cwd=path, input=raw, env=env).decode().strip()

    git("init", "--bare", "--template=", "-q")
    blob = git("hash-object", "-w", "--stdin", raw=data)
    kind = "commit" if mode == "160000" else "blob"
    oid = "1" * 40 if kind == "commit" else blob
    return git("mktree", "--missing", raw=f"{mode} {kind} {oid}\t{name}\n".encode())
