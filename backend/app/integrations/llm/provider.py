"""服务端配置的单一 Chat Completions 服务。无重定向、自动重试或备用服务。"""
import hashlib
import http.client
import json
import os
import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from .metering import ModelStop


@dataclass(frozen=True)
class Provider:
    endpoint: str
    model: str
    region: str
    projects: tuple[int, ...]
    limits: tuple[int, int]
    secret: str = field(repr=False)
    max_input: int = 16000
    max_output: int = 2048
    timeout: int = 40
    max_calls: int = 4
    deadline: int = 180
    review_batch_size: int = 4
    review_parallelism: int = 1
    retry_unsent: bool = False
    planning_enabled: bool = False
    delivery_enabled: bool = False
    supervision_enabled: bool = False
    # 按高峰、输入缓存未命中保守估算，单位为元/百万 tokens。
    price_version: str = "deepseek-flash-20261227-peak"
    input_price: int = 2
    output_price: int = 8

    @property
    def requirements_enabled(self) -> bool:
        """需求仅在需求专属、双向复核或显式五角色回放中可用。"""
        return self.planning_enabled or not (self.delivery_enabled or self.supervision_enabled)

    @property
    def version(self) -> str:
        settings = {k: v for k, v in vars(self).items() if k != "secret"}
        if not self.supervision_enabled:
            settings.pop("supervision_enabled")
        if not self.delivery_enabled:
            settings.pop("delivery_enabled")  # 保留现有需求、规划作业的配置摘要。
        return hashlib.sha256(json.dumps(["srs-graph-v1", settings], sort_keys=True).encode()).hexdigest()

    @classmethod
    def load(cls) -> "Provider | None":
        if os.getenv("CPAC_MODEL_MODE", "SAMPLE") == "SAMPLE":
            return None
        if os.getenv("CPAC_MODEL_MODE") != "REAL":
            raise ValueError("CPAC_MODEL_MODE 仅允许 SAMPLE 或 REAL")
        secret = os.getenv("DEEPSEEK_API_KEY", "").strip()
        scope = os.getenv("CPAC_MODEL_SCOPE")
        replay = scope == "FICTIONAL_REPLAY"
        workers = os.getenv("CPAC_REPLAY_WORKERS") if replay else None
        if workers is not None and workers not in ("1", "2"):
            raise ValueError("回放复核只允许串行或两路并行")
        if (not replay and scope not in ("FICTIONAL_SRS", "FICTIONAL_SRS_PLAN", "FICTIONAL_DELIVERY",
                                         "FICTIONAL_SUPERVISION")
                or not secret or any(ord(c) < 33 or ord(c) > 126 for c in secret)):
            raise ValueError("请确认虚构案例授权和 DeepSeek 服务端凭据")
        try:
            limits = tuple(int(os.getenv("CPAC_MODEL_" + scope + "_TOKENS", "100000"))
                           for scope in ("GLOBAL", "PROJECT"))
        except ValueError:
            raise ValueError("模型额度必须为整数") from None
        if not all(0 <= n <= 100000 for n in limits):
            raise ValueError("本地联调额度范围为 0 到 100000 tokens")
        return cls("https://api.deepseek.com/chat/completions", "deepseek-flash",
                   "CN", (1,), limits, secret,
                   review_batch_size=2 if workers else 4, review_parallelism=int(workers or 1),
                   planning_enabled=replay or scope == "FICTIONAL_SRS_PLAN",
                   delivery_enabled=replay or scope == "FICTIONAL_DELIVERY",
                   supervision_enabled=replay or scope == "FICTIONAL_SUPERVISION")

    def allows(self, project) -> bool:
        return (project.id in self.projects and project.title == "实验室设备预约系统"
                and project.initial_requirement == "学生选择设备和时段提交预约。多人同时预约时，只允许一人成功。")


@dataclass(frozen=True)
class Reply:
    content: str = field(repr=False, default="")
    usage: tuple[int, int] | None = None
    error: str | None = None


# 防误贴常见凭据。任意个人信息仍需提交者自行核对。
SENSITIVE = re.compile(
    r"sk-[a-z0-9_-]{12,}|gh[pousr]_[a-z0-9]{12,}|github_pat_|-----BEGIN [A-Z ]*PRIVATE KEY|"
    r"bearer\s+\S+|(?:api[_-]?key|password|密码|密钥|令牌)\s*[:：=]\s*\S+", re.I)


def payload(cfg: Provider, instruction: str, data: dict) -> bytes:
    material = json.dumps(data, ensure_ascii=False)
    if SENSITIVE.search(material) or (cfg.secret and cfg.secret in material):
        raise ModelStop("SENSITIVE_INPUT")
    body = json.dumps({
        "model": cfg.model, "max_tokens": cfg.max_output, "thinking": {"type": "disabled"}, "stream": False,
        "response_format": {"type": "json_object"},
        "messages": [{"role": "system", "content": instruction},
                     {"role": "user", "content": material}]
    }, ensure_ascii=False).encode()
    # 只支持部署方已验证 UTF-8 字节数加消息封装余量能覆盖输入的模型。
    if len(body) + 512 > cfg.max_input:
        raise ModelStop("INPUT_LIMIT")
    return body


def decode(status: int, raw: bytes) -> Reply:
    try:
        data = json.loads(raw)
    except (ValueError, UnicodeError, RecursionError):
        data = None
    usage = None
    if isinstance(data, dict) and isinstance(data.get("usage"), dict):
        pair = tuple(data["usage"].get(k) for k in ("prompt_tokens", "completion_tokens"))
        if all(type(v) is int and 0 <= v <= 2**31-1 for v in pair):
            usage = pair
    if status != 200:
        code = {401: "PROVIDER_AUTH", 402: "PROVIDER_BALANCE", 403: "PROVIDER_DENIED", 429: "PROVIDER_LIMIT"}
        return Reply(usage=usage, error=code.get(status, "PROVIDER_ERROR"))
    try:
        choice = data["choices"][0]
        msg = choice["message"]
        if msg.get("refusal") or choice.get("finish_reason") == "content_filter":
            return Reply(usage=usage, error="PROVIDER_DENIED")
        if choice.get("finish_reason") != "stop" or msg.get("tool_calls"):
            return Reply(usage=usage, error="INCOMPLETE_OUTPUT")
        if isinstance(msg["content"], str):
            return Reply(msg["content"], usage)
    except (KeyError, IndexError, TypeError, AttributeError):
        pass
    return Reply(usage=usage, error="INVALID_OUTPUT")


def send(cfg: Provider, body: bytes, timeout: float) -> Reply:
    url = urlsplit(cfg.endpoint)
    transport = http.client.HTTPSConnection
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if cfg.secret:
        headers["Authorization"] = "Bearer " + cfg.secret
    conn = transport(url.hostname, url.port, timeout=timeout)
    try:
        try:
            conn.connect()
        except (OSError, http.client.HTTPException):
            # TCP/TLS 尚未完成，没有提交 HTTP 请求。
            return Reply(error="NOT_SENT")
        conn.request("POST", url.path, body=body, headers=headers)
        response = conn.getresponse()
        raw = response.read(1024 * 1024 + 1)
        if len(raw) > 1024 * 1024:
            return Reply(error="INVALID_OUTPUT")
        return decode(response.status, raw)
    except TimeoutError:
        return Reply(error="PROVIDER_TIMEOUT")
    except (OSError, http.client.HTTPException, ValueError):
        return Reply(error="CONNECTION_UNKNOWN")
    finally:
        conn.close()
