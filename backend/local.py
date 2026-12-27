"""从 backend 运行。临时 MySQL 只发布回环端口，退出清理本次实例。"""
import argparse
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

from app.config import database
from app.main import create_app
from app.seed import seed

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
    parser.add_argument("action", choices=["check", "demo", "api"])
    parser.add_argument("--port", type=int, default=8010)
    parser.add_argument("--web-port", type=int, default=5173)
    args = parser.parse_args()
    if args.action == "demo" and not (DIST / "index.html").is_file():
        parser.error("请先在 frontend 执行 npm run build")
    origin_port = args.web_port if args.action == "api" else args.port
    os.environ["APP_ORIGIN"] = f"http://127.0.0.1:{origin_port}"
    if args.action == "check":
        os.environ["DEMO_PASSWORD"] = secrets.token_urlsafe(24)
    cid = create_db(args.action == "check")
    try:
        docker("start", cid)
        prepare(cid)
        if args.action == "check":
            subprocess.run([sys.executable, "-m", "pytest", "-q", "-rs"], cwd=ROOT, check=True)
        else:
            app = create_app()
            if args.action == "demo":
                app.mount("/", StaticFiles(directory=DIST, html=True))
            uvicorn.run(app, host="127.0.0.1", port=args.port, access_log=False)
    finally:
        docker("rm", "--force", "--volumes", cid)
        print("Temporary MySQL removed", flush=True)


if __name__ == "__main__":
    main()
