"""RustFS 私有桶。只接受后端分配的对象地址，读取时同时验证长度与摘要。"""
import hashlib
import re
from contextlib import closing
from uuid import uuid4

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

MAX_BYTES = 10 * 1024 * 1024


class StorageError(Exception):
    """外部错误统一收敛，避免暴露桶、对象键或连接信息。"""


class EvidenceMismatch(StorageError):
    """已登记材料缺失或不可信。"""


def client(endpoint: str, access: str, secret: str):
    if not re.fullmatch(r"http://127\.0\.0\.1:[0-9]{1,5}", endpoint) or not access or not secret:
        raise ValueError("演示仅可使用隔离的回环存储")
    return boto3.session.Session().client(
        "s3", endpoint_url=endpoint, region_name="us-east-1",
        aws_access_key_id=access, aws_secret_access_key=secret,
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}, proxies={},
                      retries={"total_max_attempts": 1}, connect_timeout=3, read_timeout=7))


class Storage:
    def __init__(self, sdk, bucket: str):
        self.sdk = sdk
        self.bucket = bucket

    def write(self, project: int, data: bytes) -> tuple[str, int, str]:
        """事务外上传且完整回读后才能登记快照。"""
        if not 0 < len(data) <= MAX_BYTES:
            raise StorageError
        key = f"projects/{project}/snapshots/{uuid4().hex}"
        digest = hashlib.sha256(data).hexdigest()
        try:
            self.sdk.put_object(Bucket=self.bucket, Key=key, Body=data, IfNoneMatch="*",
                                Metadata={"sha256": digest}, ContentType="application/octet-stream")
        except (BotoCoreError, ClientError):
            raise StorageError from None
        self.read(project, key, len(data), digest)
        return key, len(data), digest

    def read(self, project: int, key: str, size: int, digest: str) -> bytes:
        if not re.fullmatch(rf"projects/{project}/snapshots/[a-f0-9]{{32}}", key) or not 0 < size <= MAX_BYTES:
            raise EvidenceMismatch
        return self._verified(key, size, digest)

    def _verified(self, key: str, size: int, digest: str) -> bytes:
        try:
            info = self.sdk.head_object(Bucket=self.bucket, Key=key)
            if info["ContentLength"] != size or info["Metadata"].get("sha256") != digest:
                raise EvidenceMismatch
            result = self.sdk.get_object(Bucket=self.bucket, Key=key)
            with closing(result["Body"]) as stream:
                raw = stream.read(size + 1)
            if len(raw) != size or hashlib.sha256(raw).hexdigest() != digest:
                raise EvidenceMismatch
            return raw
        except ClientError as exc:
            if exc.response["ResponseMetadata"]["HTTPStatusCode"] == 404:
                raise EvidenceMismatch from None
            raise StorageError from None
        except BotoCoreError:
            raise StorageError from None

    def markdown(self, project: int, document: int, version: int, data: bytes) -> bytes:
        """按冻结版本和模板定位可重建副本，绝不覆盖交付证据。"""
        return self.export(project, document, version, data, "md")

    def export(self, project: int, document: int, version: int, data: bytes, fmt: str) -> bytes:
        """各格式独立校验和重建，禁止客户端控制对象路径。"""
        if fmt not in ("md", "docx") or not 0 < len(data) <= MAX_BYTES:
            raise StorageError
        digest = hashlib.sha256(data).hexdigest()
        key = f"projects/{project}/exports/{document}/v{version}/template-1.{fmt}"
        try:
            return self._verified(key, len(data), digest)
        except EvidenceMismatch:
            try:
                self.sdk.put_object(Bucket=self.bucket, Key=key, Body=data,
                                    Metadata={"sha256": digest}, ContentType="text/markdown")
            except (BotoCoreError, ClientError):
                raise StorageError from None
            return self._verified(key, len(data), digest)
