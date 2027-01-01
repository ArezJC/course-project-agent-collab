"""从 backend 运行。临时 MySQL 只发布回环端口，退出清理本次实例。"""
import argparse
from contextlib import ExitStack
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import time

import pymysql
import uvicorn
from fastapi.staticfiles import StaticFiles

from app.core import local_env
from app.db.engine import database
from app.db.seed import seed
from app.db.local_storage import temporary_storage
from app.integrations.github import GitHub, RemoteError
from app.main import create_app
from app.modules.snapshots.bindings import Access
from app.modules.snapshots.fixture import configure

ROOT = Path(__file__).resolve().parent
DIST = ROOT.parent / "frontend" / "dist"
MYSQL_IMAGE = "docker.io/library/mysql:8.4"


def docker(*args, extra=None):
    # 固定使用本机 Docker，避免开发者的远程 context 接收测试凭据或清理命令。
    command = ["docker", "--host", "unix:///var/run/docker.sock", *args]
    env = os.environ.copy()
    for key in ("DOCKER_CONTEXT", "DOCKER_HOST", "DOCKER_TLS_VERIFY", "DOCKER_TLS"):
        env.pop(key, None)
    try:
        return subprocess.check_output(command, env={**env, **(extra or {})}, text=True).strip()
    except FileNotFoundError:
        raise SystemExit("找不到 docker，请先安装 Docker 并启动 docker.service。") from None
    except subprocess.CalledProcessError:
        hint = ""
        if args[0] == "create":
            hint = f"请检查本机 Docker 服务、当前会话的套接字权限及镜像 {MYSQL_IMAGE}。"
        raise SystemExit(f"docker {args[0]} 失败。{hint}") from None


def create_db(test):
    suffix = secrets.token_hex(6)
    name = "cpac-p0-" + suffix
    db_name = "cpac_demo_" + suffix + ("_test" if test else "")
    env = {"MYSQL_DATABASE": db_name, "MYSQL_USER": "cpac",
           "MYSQL_PASSWORD": secrets.token_hex(24), "MYSQL_ROOT_PASSWORD": secrets.token_hex(24)}
    os.environ.update(DB_HOST="127.0.0.1", DB_NAME=env["MYSQL_DATABASE"], DB_USER=env["MYSQL_USER"],
                      DB_PASSWORD=env["MYSQL_PASSWORD"], APP_MODE="demo",
                      APP_ENV="test" if test else "development")
    cid = docker("create", "--pull=never", "--name", name,
                 "--tmpfs", "/var/lib/mysql:rw,size=768m", "-p", "127.0.0.1::3306",
                 *[arg for k in env for arg in ("--env", k)], MYSQL_IMAGE,
                 extra=env)
    if not re.fullmatch("[a-f0-9]{64}", cid):
        raise RuntimeError("未取得容器 ID")
    print("Isolated MySQL:", name, flush=True)
    return cid


def prepare(cid):
    addr = docker("port", cid, "3306/tcp")
    if not re.fullmatch(r"127\.0\.0\.1:\d+", addr):
        raise RuntimeError("MySQL 端口映射不符合本地隔离要求")
    os.environ["DB_PORT"] = addr.split(":")[1]
    for attempt in range(45):
        try:
            with pymysql.connect(host="127.0.0.1", port=int(os.environ["DB_PORT"]),
                                 user=os.environ["DB_USER"], password=os.environ["DB_PASSWORD"],
                                 database=os.environ["DB_NAME"], connect_timeout=2, read_timeout=4) as db:
                print("Connected:", db.get_server_info(), flush=True)
            break
        except pymysql.err.OperationalError:
            if attempt == 44:
                raise
            time.sleep(1)
    for args in (["heads"], ["upgrade", "head"], ["current"]):
        subprocess.run([sys.executable, "-m", "alembic", *args], cwd=ROOT, check=True)
    engine = database()
    try:
        seed(engine)
    finally:
        engine.dispose()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["check", "demo", "api", "set-key", "key-status"])
    parser.add_argument("--deepseek", action="store_true", help="本次演示使用 DeepSeek")
    parser.add_argument("--port", type=int, default=8010)
    parser.add_argument("--web-port", type=int, default=5173)
    parser.add_argument("--delivery", action="store_true", help="启用临时 RustFS 交付演示")
    fixtures = parser.add_mutually_exclusive_group()
    fixtures.add_argument("--platform-fixture", type=Path, metavar="FILE",
                          help="获准的 GitHub 或 Gitee 专用私有配置文件")
    fixtures.add_argument("--github-fixture", metavar="OWNER/REPO",
                        help="仅授权演示项目 1 的组长读取指定 GitHub 测试仓库")
    args = parser.parse_args()
    source = None
    hook = None
    if args.github_fixture or args.platform_fixture:
        if args.action not in ("api", "demo") or args.deepseek:
            parser.error("仓库验证仅用于独立的本地演示")
        identity = Path(os.environ.get("CPAC_DEPLOY_IDENTITY", ""))
        try:
            if args.platform_fixture:
                source, hook = configure(args.platform_fixture, identity)
            else:
                source = GitHub(args.github_fixture, identity)
        except (RemoteError, ValueError, OSError):
            parser.error("请核对专用平台授权、身份文件和回调配置")
    if args.deepseek and args.action not in ("demo", "api"):
        parser.error("--deepseek 仅用于 demo 或 api")
    try:
        if args.action == "set-key":
            local_env.set_key(local_env.ENV_FILE)
            print("已写入 backend/.env 并核对权限与保存内容，未调用模型。")
            return
        if args.action == "key-status":
            values = local_env.parse(local_env.read_file(local_env.ENV_FILE) or "")
            print("backend/.env 密钥已保存" if values.get(local_env.KEY) else "backend/.env 尚未保存密钥")
            return
        if source or args.action == "check":
            model = {"CPAC_MODEL_MODE": "SAMPLE"}
        else:
            model = local_env.load(local_env.ENV_FILE, deepseek=args.deepseek)
    except (ValueError, OSError) as exc:
        parser.error(str(exc) if isinstance(exc, ValueError) else "无法读写 backend/.env")
    if args.action == "demo" and not (DIST / "index.html").is_file():
        parser.error("请先在 frontend 执行 npm run build")
    origin_port = args.web_port if args.action == "api" else args.port
    os.environ["APP_ORIGIN"] = f"http://127.0.0.1:{origin_port}"
    os.environ.pop(local_env.KEY, None)
    if args.action == "check":
        os.environ["CPAC_MODEL_MODE"] = "SAMPLE"
        os.environ["DEMO_PASSWORD"] = secrets.token_urlsafe(24)
    stack = ExitStack()
    cid = create_db(args.action == "check")
    try:
        docker("start", cid)
        prepare(cid)
        if args.action == "check":
            subprocess.run([sys.executable, "-m", "pytest", "-q", "-rs"], cwd=ROOT, check=True)
        else:
            os.environ.update(model)
            try:
                access = (Access(1, 1, source, stack.enter_context(temporary_storage(docker)), hook)
                          if source else None)
                if args.delivery and not access:
                    app = create_app(storage=stack.enter_context(temporary_storage(docker)))
                else:
                    app = create_app(access=access) if access else create_app()
            finally:
                os.environ.pop(local_env.KEY, None)
            if args.action == "demo":
                app.mount("/", StaticFiles(directory=DIST, html=True))
            uvicorn.run(app, host="127.0.0.1", port=args.port, access_log=False)
    finally:
        try:
            stack.close()
        finally:
            docker("rm", "--force", "--volumes", cid)
        print("Temporary MySQL removed", flush=True)


if __name__ == "__main__":
    main()
