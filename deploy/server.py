"""仅在隔离的 Compose 演示网络内启动，禁用真实外联。"""
import http.client
import os
import time

import boto3
import uvicorn
from alembic import command
from alembic.config import Config
from botocore.config import Config as S3Config
from botocore.exceptions import BotoCoreError, ClientError
from sqlalchemy import text

from app.core.config import Settings
from app.db.engine import database
from app.db.seed import seed
from app.integrations.rustfs import Storage
from app.main import create_app


def storage() -> Storage:
    sdk = boto3.session.Session().client(
        "s3", endpoint_url="http://files:9000", region_name="us-east-1",
        aws_access_key_id=os.environ.pop("RUSTFS_ACCESS_KEY"),
        aws_secret_access_key=os.environ.pop("RUSTFS_SECRET_KEY"),
        config=S3Config(signature_version="s3v4", s3={"addressing_style": "path"}, proxies={},
                        retries={"total_max_attempts": 1}, connect_timeout=3, read_timeout=7))
    bucket = "cpac-demo"
    for _ in range(30):
        try:
            if bucket not in [b["Name"] for b in sdk.list_buckets()["Buckets"]]:
                sdk.create_bucket(Bucket=bucket)
            break
        except (ClientError, BotoCoreError):
            time.sleep(1)
    else:
        raise RuntimeError("私有桶未就绪")
    key = "health/probe"
    sdk.put_object(Bucket=bucket, Key=key, Body=b"private")
    if sdk.get_object(Bucket=bucket, Key=key)["Body"].read() != b"private":
        raise RuntimeError("存储回读失败")
    probe = http.client.HTTPConnection("files", 9000, timeout=5)
    try:
        probe.request("GET", f"/{bucket}/{key}")
        if probe.getresponse().status != 403:
            raise RuntimeError("匿名访问未明确拒绝")
    finally:
        probe.close()
    return Storage(sdk, bucket)


def main() -> None:
    if not Settings.load().demo or os.environ["DB_HOST"] != "db" or os.environ["CPAC_MODEL_MODE"] != "SAMPLE":
        raise RuntimeError("仅限独立演示环境")
    command.upgrade(Config("alembic.ini"), "head")
    engine = database()
    try:
        with engine.connect() as conn:
            empty = not conn.scalar(text("SELECT COUNT(*) FROM users"))
        if empty:
            seed(engine, compose=True)
    finally:
        engine.dispose()
    uvicorn.run(create_app(storage=storage()), host="0.0.0.0", port=8000, access_log=False)


if __name__ == "__main__":
    main()
