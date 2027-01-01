"""本机专属虚构项目的可选平台配置。只从仓库外私有文件取服务端凭据。"""
import secrets
from pathlib import Path

from app.integrations.gitee import Gitee
from app.integrations.github import GitHub, RemoteError
from app.integrations.platform_api import PlatformAPI, protected
from app.modules.snapshots.hooks import Hook


def configure(path: Path, identity: Path) -> tuple[GitHub, Hook | None]:
    """凭据只用于本次进程。未配置回调版本时不注册 HTTP 回调。"""
    data = protected(path)
    try:
        platform, repository = data["platform"], data["repository"]
        if data["project"] != 1 or data["actor"] != 1:
            raise RemoteError
        accounts = {}
        members = set()
        for row in data.get("accounts", []):
            uid, sender = row["member_id"], row["platform_id"]
            if (type(uid) is not int or type(sender) is not int or min(uid, sender) < 1
                    or uid in members or sender in accounts):
                raise RemoteError
            members.add(uid)
            accounts[sender] = uid, row["credential"]
        api = PlatformAPI(platform, repository, data["repository_id"], data.get("reader", ""),
                          accounts, Path(data["proof"]) if platform == "GITEE" else None)
        source = (Gitee(repository, identity, api.grant) if platform == "GITEE"
                  else GitHub(repository, identity))
        if "binding_version" not in data:
            return source, None
        version = data["binding_version"]
        secret = data["hook_secret"].encode()
        if type(version) is not int or version < 1 or len(secret) < 32:
            raise RemoteError
        if platform == "GITEE":
            return source, Hook(platform, 1, version, api.repository_id, secrets.token_bytes(32),
                                api=api, native_secret=secret)
        return source, Hook(platform, 1, version, api.repository_id, secret, api=api)
    except (ValueError, KeyError, TypeError, AttributeError, OSError):
        raise RemoteError from None
