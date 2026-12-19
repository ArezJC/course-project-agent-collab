"""仅在本机 WSL 内运行。以标准输入的生命周期管理本次 Podman 容器。"""
import json
import os
import re
import secrets
import select
import signal
import socket
import subprocess
import sys
import time


def podman(*args, env=None):
    return subprocess.check_output(
        ["podman", "--remote=false", *args], env=env, text=True, stdin=subprocess.DEVNULL
    ).strip()


def serve():
    if os.geteuid() == 0:
        raise SystemExit("Use a non-root WSL account.")
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    if not select.select([0], [], [], 10)[0]:
        raise SystemExit("No input from launcher")
    config = json.loads(sys.stdin.readline())
    name = config["name"]
    if not re.fullmatch(r"cpac-[0-9a-f]{20}-(test|smoke|dev)", name):
        raise SystemExit("Invalid instance name")
    if not re.fullmatch(r"[0-9a-f]{64}", config["password"]):
        raise SystemExit("Invalid DB credential format")
    env = dict(os.environ, MYSQL_USER="courseapp", MYSQL_PASSWORD=config["password"],
               MYSQL_ROOT_PASSWORD=secrets.token_hex(32),
               MYSQL_DATABASE="cpac_test" if name.endswith("-test") else "cpac_demo")
    volume = ["-v", name + "-data:/var/lib/mysql"] if name.endswith("-dev") else []
    container = podman(
        "run", "--rm", "-d", "--pull=never", "--name", name,
        "-p", "127.0.0.1::3306", *volume,
        "-e", "MYSQL_USER", "-e", "MYSQL_PASSWORD", "-e", "MYSQL_ROOT_PASSWORD",
        "-e", "MYSQL_DATABASE", "docker.io/library/mysql:8.4", env=env,
    )
    if not re.fullmatch(r"[0-9a-f]{64}", container):
        raise SystemExit("Invalid container ID")
    try:
        binding = podman("port", container, "3306/tcp")
        if not re.fullmatch(r"127\.0\.0\.1:[0-9]+", binding):
            raise SystemExit("Unexpected port binding")
        port = int(binding.split(":")[1])
        for _ in range(90):
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=2) as db:
                    if db.recv(5, socket.MSG_WAITALL)[4:] == b"\x0a":
                        break
            except OSError:
                # 初始化期间端口已发布，但 mysqld 尚未接受 TCP 连接。
                pass
            time.sleep(1)
        else:
            raise SystemExit("MySQL failed to send its greeting")
        print(port, flush=True)
        sys.stdin.read()
    finally:
        podman("stop", "--time", "30", container)


def relay(port):
    # WSL 镜像网络不可用时也能使用。只连接本次分配的 WSL 回环端口。
    with socket.create_connection(("127.0.0.1", port), timeout=5) as db:
        db.settimeout(None)

        while True:
            readable, _, _ = select.select([0, db], [], [])
            if 0 in readable:
                data = os.read(0, 65536)
                if not data:
                    return
                db.sendall(data)
            if db in readable:
                data = db.recv(65536)
                if not data:
                    return
                sys.stdout.buffer.write(data)
                sys.stdout.buffer.flush()


if __name__ == "__main__":
    if len(sys.argv) == 1:
        serve()
    else:
        relay(int(sys.argv[1]))
