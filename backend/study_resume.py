"""获准追加额度后，从已核实的实验断点续跑。禁止自动重试。"""
import argparse
import json
import os
import time
from pathlib import Path
from uuid import uuid4

import evaluation as ev
import study
from app.core import local_env
from app.integrations.llm import provider
from app.integrations.llm.metering import ModelStop
from study_audit import audit, prefix_digest


def send_next(folder: Path, cfg: provider.Provider, transport, report: dict, node: tuple) -> None:
    """先以独占创建写下本次发送依据，崩溃留下的单边记录会阻止重发。"""
    step, prompt, data, schema, check = node
    number = report["physical"]["attempts"] + 1
    pending = report["next"]
    body = provider.payload(cfg, prompt, data)
    reserved = len(body) + 512 + cfg.max_output
    ev.require(number <= 90 and reserved == pending["reserved"] <= pending["remaining"], "已达上限")
    rid = uuid4().hex
    event = {"sample": pending["sample"], "group": pending["group"], "step": step.key,
             "role": step.role, "run_id": rid, "reserved": reserved,
             "request_sha256": study.digest(body), "input_sha256": study.workflow.fingerprint(data),
             "prompt_sha256": study.digest(prompt.encode())}
    with (folder / f"{number:02}-request.json").open("x", encoding="utf-8") as stream:
        json.dump(event, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    start = time.monotonic_ns()
    reply = transport(cfg, body, cfg.timeout)
    elapsed = (time.monotonic_ns() - start) // 1_000_000
    error = reply.error
    usage = (0, 0) if error == "NOT_SENT" else reply.usage
    output = None
    if not error:
        try:
            value = schema.model_validate_json(reply.content)
            text = value.model_dump_json()
            if provider.SENSITIVE.search(text) or (cfg.secret and cfg.secret in text):
                raise ModelStop("SENSITIVE_OUTPUT")
            if check:
                check(value)
            output = text
        except (ModelStop, ValueError):
            error = "INVALID_OUTPUT"
    status = {"INCOMPLETE_OUTPUT": "TRUNCATED", "NOT_SENT": "UNSENT",
              "PROVIDER_TIMEOUT": "TIMEOUT"}.get(error, "FAILED" if error else "OK")
    attempt = ev.Attempt(run_id=rid, elapsed_ms=elapsed, first_ms=None, reserved=reserved,
                         usage=usage, status=status, output=output)
    ev.save(folder / f"{number:02}-result.json", {"error": error, "attempt": attempt.model_dump()})
    ev.require(usage is not None and sum(usage) <= reserved
               and error in (None, "INVALID_OUTPUT", "INCOMPLETE_OUTPUT"), "异常发送立即停止")


def resume(folder: Path, cfg: provider.Provider, transport, grant: dict) -> dict:
    """同一批仅允许一份追加记录，后续启动仍从原断点累计，不重置预算。"""
    ev.require(not folder.resolve().is_relative_to(study.ROOT) and not folder.is_symlink()
               and folder.stat().st_uid == os.getuid() and not folder.stat().st_mode & 0o077,
               "需要仓库外私有目录")
    raw = (folder / "protocol.json").read_bytes()
    meta = json.loads(raw)
    ev.require(grant["protocol"] == study.digest(raw) and cfg.model == meta["schedule"]["model"]
               and list(cfg.limits) == meta["limits"] and 0 < grant["tokens"] <= 30000
               and 0 < grant["after"] < 90 and prefix_digest(folder, grant["after"]) == grant["prefix"],
               "授权断点或部署与原协议不符")
    target = folder / "supplement.json"
    if not target.exists():
        current = audit(folder, recovery={})
        ev.require("next" in current and current["physical"]["attempts"] == grant["after"]
                   and current["physical"]["tokens"] == grant["used"]
                   and current["next"]["reserved"] > current["next"]["remaining"],
                   "断点不符或原额度未阻塞")
        ev.save(target, grant)
    ev.require(json.loads(target.read_bytes()) == grant, "不允许重复追加")
    while True:
        recovery = {}
        report = audit(folder, recovery=recovery)
        if "schedule" in recovery:
            ev.save(folder / "runs.json", recovery["schedule"])
            return audit(folder)
        if "next" not in report:
            return report
        send_next(folder, cfg, transport, report, recovery["node"])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--deepseek-study", action="store_true", required=True)
    for key in ("after", "used", "tokens"):
        parser.add_argument("--" + key, type=int, required=True)
    for key in ("protocol", "prefix"):
        parser.add_argument("--" + key, required=True)
    args = parser.parse_args()
    os.environ.update(local_env.load(local_env.ENV_FILE, deepseek=True))
    cfg = provider.Provider.load()
    if cfg is None:
        raise ValueError("缺少服务配置")
    grant = {k: getattr(args, k) for k in ("after", "used", "tokens", "protocol", "prefix")}
    result = resume(args.folder, cfg, provider.send, grant)
    print(result["finished_pairs"], result["physical"]["attempts"], result["physical"]["tokens"])


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, TypeError, OSError, ModelStop):
        raise SystemExit("续跑已停止，请先离线核账，不得重发") from None
