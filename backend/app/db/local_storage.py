"""仅供本地演示与测试的独立 RustFS 实例。"""
import http.client
import re
import secrets
import time
from contextlib import contextmanager

from botocore.exceptions import BotoCoreError, ClientError

from app.integrations.rustfs import Storage, client

IMAGE = "rustfs/rustfs@sha256:2b7ab5b97481d4670de29826b09999ec809ad94e1825cec39642023477742620"


@contextmanager
def temporary_storage(docker):
    """固定本机 Docker，凭据仅运行时生成，释放指定容器。"""
    access, secret = secrets.token_hex(10), secrets.token_hex(24)
    env = {"RUSTFS_ACCESS_KEY": access, "RUSTFS_SECRET_KEY": secret}
    name = "cpac-files-" + secrets.token_hex(6)
    cid = docker("create", "--pull=never", "--name", name,
                 "--tmpfs", "/data:rw,uid=10001,gid=10001,size=512m",
                 "--tmpfs", "/logs:rw,uid=10001,gid=10001,size=64m",
                 "-p", "127.0.0.1::9000", "--env", "RUSTFS_CONSOLE_ENABLE=false",
                 "--env", "RUSTFS_ACCESS_KEY", "--env", "RUSTFS_SECRET_KEY", IMAGE, extra=env)
    if not re.fullmatch("[a-f0-9]{64}", cid):
        raise RuntimeError("RustFS 实例标识异常")
    try:
        docker("start", cid)
        address = docker("port", cid, "9000/tcp")
        if not re.fullmatch(r"127\.0\.0\.1:\d+", address):
            raise RuntimeError("RustFS 端口未隔离")
        sdk = client("http://" + address, access, secret)
        for _ in range(40):
            try:
                sdk.create_bucket(Bucket=name)
                break
            except (BotoCoreError, ClientError):
                time.sleep(0.5)
        else:
            raise RuntimeError("隔离 RustFS 未就绪")
        store = Storage(sdk, name)
        key, _, _ = store.write(0, b"private")
        probe = http.client.HTTPConnection(address, timeout=3)
        try:
            probe.request("GET", f"/{name}/{key}")
            if probe.getresponse().status != 403:
                raise RuntimeError("匿名访问未明确拒绝")
        finally:
            probe.close()
        yield store
    finally:
        docker("rm", "--force", "--volumes", cid)
