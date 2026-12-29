"""仅将运行所需文件与锁定依赖放进临时 Docker 上下文。"""
import shutil
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parent / "backend"


def build() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        dst = Path(tmp)
        for name in ("app", "migrations"):
            shutil.copytree(BACKEND/name, dst/name, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".env*"))
        for path in (BACKEND/"alembic.ini", HERE/"server.py", HERE/"Dockerfile"):
            shutil.copy(path, dst)
        subprocess.run(["uv", "export", "--frozen", "--no-dev", "--no-emit-project", "--no-header",
                        "--output-file", str(dst/"requirements.txt"), "--quiet"], cwd=BACKEND, check=True)
        subprocess.run(["docker", "--host", "unix:///var/run/docker.sock", "build",
                        "--force-rm", "-t", "cpac-demo-api:0010", tmp], check=True)


if __name__ == "__main__":
    build()
