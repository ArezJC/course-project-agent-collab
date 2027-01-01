"""仅将运行所需文件与锁定依赖放进临时 Docker 上下文。"""
import argparse
import hashlib
import shutil
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parent / "backend"


def prepare_wheels(directory: Path, dst: Path) -> None:
    """只将生产依赖清单允许的 wheel 放入临时构建上下文。"""
    requirements = (dst / "requirements.txt").read_text(encoding="utf-8")
    allowed = {part for part in requirements.split() if part.startswith("--hash=sha256:")}
    packages = list(directory.glob("*.whl"))
    if not packages:
        raise ValueError("本地目录中没有 wheel")
    wheels = dst / "wheels"
    wheels.mkdir()
    for package in packages:
        if package.is_symlink() or not package.is_file():
            raise ValueError("仅允许普通 wheel 文件")
        target = wheels / package.name
        shutil.copyfile(package, target)
        with target.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if f"--hash=sha256:{digest}" not in allowed:
            raise ValueError("本地 wheel 未通过生产依赖摘要校验")

    recipe = dst / "Dockerfile"
    source = recipe.read_text(encoding="utf-8")
    install = "RUN python -m pip install "
    if source.count(install) != 1:
        raise ValueError("请核对 Dockerfile 的依赖安装步骤")
    recipe.write_text(source.replace(
        install, "COPY wheels /tmp/wheels\n" + install + "--no-index --find-links=/tmp/wheels "
    ), encoding="utf-8")


def build(wheelhouse: Path | None = None) -> None:
    """构建本机演示镜像，允许从已下载的目录安装 Python 依赖。"""
    with tempfile.TemporaryDirectory() as tmp:
        dst = Path(tmp)
        for name in ("app", "migrations"):
            shutil.copytree(BACKEND/name, dst/name, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".env*"))
        for path in (BACKEND/"alembic.ini", HERE/"server.py", HERE/"Dockerfile"):
            shutil.copy(path, dst)
        subprocess.run(["uv", "export", "--frozen", "--no-dev", "--no-emit-project", "--no-header",
                        "--output-file", str(dst/"requirements.txt"), "--quiet"], cwd=BACKEND, check=True)
        if wheelhouse is not None:
            prepare_wheels(wheelhouse, dst)
        subprocess.run(["docker", "--host", "unix:///var/run/docker.sock", "build",
                        "--force-rm", "-t", "cpac-demo-api:0013-admin", tmp], check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheelhouse", type=Path, help="从此目录安装锁定的 Python wheel，禁用 pip 索引")
    build(parser.parse_args().wheelhouse)
