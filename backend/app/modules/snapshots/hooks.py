"""绑定专用的回调配置。平台账号映射须由服务端完成身份核验后提供。"""
from dataclasses import dataclass, field
from typing import Literal, Mapping

from app.integrations.platform_api import PlatformAPI


@dataclass(frozen=True)
class Hook:
    platform: Literal["GITHUB", "GITEE"]
    project: int
    version: int
    repository_id: int
    secret: bytes = field(repr=False)
    verified: Mapping[int, int] = field(default_factory=dict)

    api: PlatformAPI | None = field(default=None, repr=False)
    native_secret: bytes | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        if self.api and (self.api.platform != self.platform or self.api.repository_id != self.repository_id
                         or self.verified):
            raise ValueError("平台身份配置冲突")
        if self.native_secret is not None and (not self.api or self.platform != "GITEE"
                                               or len(self.native_secret) < 32 or self.native_secret == self.secret):
            raise ValueError("原生签名配置无效")
        if len(self.secret) < 32 or min(self.project, self.version, self.repository_id) < 1:
            raise ValueError("回调配置无效")
