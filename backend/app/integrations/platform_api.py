"""部署端限定的只读平台 API。凭据不进 URL、日志、浏览器或 Git 子进程。"""
import base64
import hashlib
import hmac
import http.client
import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from time import time
from urllib.parse import unquote
from uuid import NAMESPACE_URL, uuid5

from app.core.local_env import read_file
from app.integrations.gitee import Grant
from app.integrations.github import REPO, SHA, RemoteError, valid_branch


def protected(path: Path) -> dict:
    """由部署服务提供的用户私有文件，禁止链接、越权及仓库内配置。"""
    if not path.is_absolute() or path.resolve().is_relative_to(Path(__file__).resolve().parents[3]):
        raise RemoteError
    try:
        data = json.loads(read_file(path) or "")
    except (ValueError, OSError, RecursionError):
        raise RemoteError from None
    if not isinstance(data, dict):
        raise RemoteError
    return data


def get(platform: str, path: str, token: str) -> dict | list:
    """固定主机、不跟随跳转、限制读取时间与响应大小。"""
    if not isinstance(token, str) or not re.fullmatch(r"[!-~]{8,512}", token):
        raise RemoteError
    host, prefix = {"GITHUB": ("api.github.com", ""), "GITEE": ("gitee.com", "/api/v5")}[platform]
    conn = http.client.HTTPSConnection(host, timeout=4)
    try:
        conn.request("GET", prefix + path, headers={"Authorization": "Bearer " + token,
                     "Accept": "application/json", "User-Agent": "cpac-repository"})
        response = conn.getresponse()
        if response.status != 200:
            raise RemoteError
        raw = response.read(1048577)
        if len(raw) > 1048576:
            raise RemoteError
        data = json.loads(raw)
        if not isinstance(data, (dict, list)):
            raise RemoteError
        return data
    except (OSError, ValueError, http.client.HTTPException, RecursionError):
        raise RemoteError from None
    finally:
        conn.close()


@dataclass(frozen=True)
class PlatformAPI:
    """只接受服务端分配的仓库与用户凭据。每次读取重新核对外部身份。"""

    platform: str
    repository: str
    repository_id: int
    token: str = field(repr=False)
    accounts: dict[int, tuple[int, str]] = field(default_factory=dict, repr=False)
    proof: Path | None = None

    def __post_init__(self) -> None:
        if (self.platform not in ("GITHUB", "GITEE") or not REPO.fullmatch(self.repository)
                or type(self.repository_id) is not int or self.repository_id < 1):
            raise ValueError("平台或仓库标识无效")

    def member(self, sender: int) -> int | None:
        """平台账户编号只用于选择部署端凭据，必须与平台返回的本人编号相同。"""
        if sender not in self.accounts:
            return None
        uid, credential = self.accounts[sender]
        try:
            profile = get(self.platform, "/user", credential)
        except RemoteError:
            return None
        if isinstance(profile, dict) and type(profile.get("id")) is int and profile["id"] == sender:
            return uid
        return None

    def grant(self, public: bytes) -> Grant:
        """同时核对私仓身份、部署公钥、独占只读证明。任何一项缺失即停止。"""
        if self.platform != "GITEE" or not self.proof:
            raise RemoteError
        proof = protected(self.proof)
        key_id, expiry = proof.get("key_id"), proof.get("expires_at")
        if (type(key_id) is not int or key_id <= 0 or type(expiry) not in (float, int)
                or not time() < expiry <= time() + 300 or proof.get("repository") != self.repository
                or type(proof.get("repository_id")) is not int or proof["repository_id"] != self.repository_id
                or proof.get("public_sha256") != hashlib.sha256(public).hexdigest()
                or proof.get("read_only") is not True or proof.get("single_repository") is not True):
            raise RemoteError
        path = "/repos/" + self.repository
        repo = get("GITEE", path, self.token)
        if (not isinstance(repo, dict) or type(repo.get("id")) is not int or repo["id"] != self.repository_id
                or repo.get("private") is not True or repo.get("html_url") != "https://gitee.com/" + self.repository):
            raise RemoteError
        key = get("GITEE", f"{path}/keys/{key_id}", self.token)
        if (not isinstance(key, dict) or type(key.get("id")) is not int or key["id"] != key_id
                or not isinstance(key.get("key"), str) or key.get("read_only", True) is not True
                or b" ".join(key["key"].encode().split()[:2]) != public):
            raise RemoteError
        return Grant(self.repository, public, True, True, expiry)

    def push(self, raw: bytes, stamp: str, signature: str, secret: bytes) -> tuple[str, bytes]:
        """原生签名只认证时间戳，另用平台事件核对正文和稳定投递编号。"""
        if (self.platform != "GITEE" or not re.fullmatch("[0-9]{13}", stamp)
                or abs(time() - int(stamp) / 1000) > 300):
            raise RemoteError
        expected = base64.b64encode(hmac.digest(secret, stamp.encode() + b"\n" + secret, "sha256"))
        if not hmac.compare_digest(expected, unquote(signature).encode()):
            raise RemoteError
        try:
            data = json.loads(raw)
            sender, repo = data["sender"]["id"], data["repository"]
            ref, sha, before = data["ref"], data["after"], data["before"]
            if (data["hook_name"] != "push_hooks" or data.get("deleted") or sha == "0"*40
                    or type(repo["id"]) is not int or repo["id"] != self.repository_id
                    or type(sender) is not int or not 0 < sender < 2**63
                    or not ref.startswith("refs/heads/") or not valid_branch(ref[11:])
                    or not SHA.fullmatch(sha) or not SHA.fullmatch(before)
                    or str(data.get("timestamp", stamp)) != stamp):
                raise RemoteError
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
            raise RemoteError from None
        events = get("GITEE", f"/repos/{self.repository}/events", self.token)
        if not isinstance(events, list):
            raise RemoteError
        for event in events:
            try:
                payload = event["payload"]
                created = datetime.fromisoformat(event["created_at"])
                if (event["type"] != "PushEvent" or created.tzinfo is None
                        or abs(created.timestamp() - int(stamp) / 1000) > 300
                        or not re.fullmatch("[1-9][0-9]{0,30}", str(event["id"]))
                        or type(event["actor"]["id"]) is not int or event["actor"]["id"] != sender
                        or type(event["repo"]["id"]) is not int or event["repo"]["id"] != self.repository_id
                        or payload["ref"] != ref or payload["before"] != before
                        or payload.get("after", payload.get("head")) != sha):
                    continue
                delivery = str(uuid5(NAMESPACE_URL, f"https://gitee.com/{self.repository}/events/{event['id']}"))
                message = {"delivery": delivery, "ref": ref, "after": sha, "sender": {"id": sender},
                           "repository": {"id": self.repository_id, "full_name": self.repository}}
                return delivery, json.dumps(message, sort_keys=True).encode()
            except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
                continue
        raise RemoteError
