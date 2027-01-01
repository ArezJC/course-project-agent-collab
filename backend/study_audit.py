"""只读核对 8.6 逐次实验记录。中断时仅统计实际尝试，绝不补造未发送记录。"""
import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

import evaluation as ev
import study
from app.integrations.llm.provider import Provider


def prefix_digest(folder: Path, count: int) -> str:
    """按序绑定断点之前的每份请求摘要和结算记录。"""
    digest = hashlib.sha256()
    for number in range(1, count + 1):
        for kind in ("request", "result"):
            digest.update(hashlib.sha256((folder / f"{number:02}-{kind}.json").read_bytes()).digest())
    return digest.hexdigest()


def audit(folder: Path, *, reviewed: dict | None = None, recovery: dict | None = None) -> dict:
    """以固定图重建每次请求，核对顺序、角色、同源输入、响应引用与预留额度。"""
    meta = json.loads((folder / "protocol.json").read_bytes())
    schedule = meta["schedule"]
    ev.require(schedule["pairs"] == ev.template()["pairs"] and
               json.loads((folder / "inputs.json").read_bytes()) == ev.inputs(), "实验输入变化")
    ev.require(study.digest((folder / "rubric.md").read_bytes()) == meta["rubric_sha256"]
               == study.digest(study.RUBRIC.read_bytes()), "核验清单变化")
    sources = {Path(m.__file__).name: study.digest(Path(m.__file__).read_bytes())
               for m in (study, ev, study.workflow, study.planning, study.requirements, study.provider)}
    ev.require(sources == meta["sources"], "实验源版本变化")
    cfg = Provider("", schedule["model"], "CN", (), tuple(meta["limits"]), "")
    ev.require(schedule["prompt_version"] == study.VERSION and schedule["sampling"] == study.SAMPLING
               and schedule["extra_budget"] == 2 * (cfg.max_input + cfg.max_output)
               and schedule["rates"] == [str(cfg.input_price), str(cfg.output_price)]
               and meta["price_version"] == cfg.price_version, "实验协议变化")
    requests = sorted(folder.glob("*-request.json"))
    replies = sorted(folder.glob("*-result.json"))
    ev.require(len(requests) == len(replies) <= 90, "有未核实的发送或多余记录")
    boundary = len(requests)
    ceiling = min(cfg.limits)
    supplement = folder / "supplement.json"
    if supplement.exists():
        grant = json.loads(supplement.read_bytes())
        boundary = grant["after"]
        ev.require(type(boundary) is int and 0 < boundary <= len(requests)
                   and type(grant["tokens"]) is int and 0 < grant["tokens"] <= 30000
                   and grant["protocol"] == study.digest((folder / "protocol.json").read_bytes())
                   and grant["prefix"] == prefix_digest(folder, boundary), "追加记录与断点不符")
    calls = []
    seen = set()
    complete = 0
    pending = {}
    available = {}
    spent = 0
    stopped = False

    class Incomplete(Exception):
        """顺序到达尚未执行的节点。"""

    def replay(step, prompt, data, schema, check):
        nonlocal spent, stopped, ceiling
        n = len(calls)
        if n == boundary and supplement.exists():
            ev.require(spent == grant["used"] and not stopped, "断点消耗或状态异常")
            ceiling = spent + grant["tokens"]
        if n == len(requests):
            body = study.provider.payload(cfg, prompt, data)
            pending.update(sample=sample, group=group, step=step.key,
                           reserved=len(body) + 512 + cfg.max_output, remaining=ceiling - spent)
            if recovery is not None:
                ev.require(not stopped, "异常发送禁止续跑")
                recovery.update(node=(step, prompt, data, schema, check))
            raise Incomplete
        ev.require(not stopped, "异常状态后存在额外发送")
        ev.require(requests[n].name == f"{n+1:02}-request.json" and
                   replies[n].name == f"{n+1:02}-result.json", "尝试序号不连续")
        request = json.loads(requests[n].read_bytes())
        reply = json.loads(replies[n].read_bytes())
        attempt = ev.Attempt.model_validate_json(json.dumps(reply["attempt"]))
        body = study.provider.payload(cfg, prompt, data)
        reserved = len(body) + 512 + cfg.max_output
        ev.require(request == {"sample": sample, "group": group, "step": step.key, "role": step.role,
                               "run_id": attempt.run_id, "reserved": reserved,
                               "request_sha256": study.digest(body),
                               "input_sha256": study.workflow.fingerprint(data),
                               "prompt_sha256": study.digest(prompt.encode())}, "请求与原稿或角色不符")
        ev.require(attempt.run_id not in seen and attempt.reserved == reserved
                   and spent + reserved <= ceiling, "重复引用或额度异常")
        seen.add(attempt.run_id)
        error = reply["error"]
        status = {"INCOMPLETE_OUTPUT": "TRUNCATED", "NOT_SENT": "UNSENT",
                  "PROVIDER_TIMEOUT": "TIMEOUT"}.get(error, "FAILED" if error else "OK")
        ev.require(attempt.status == status and (attempt.usage is None or min(attempt.usage) >= 0)
                   and (status != "UNSENT" or attempt.usage == (0, 0)), "状态或计量异常")
        stopped = (attempt.usage is None or sum(attempt.usage) > reserved or
                   error not in (None, "INVALID_OUTPUT", "INCOMPLETE_OUTPUT"))
        spent += sum(attempt.usage) if attempt.usage else reserved
        calls.append(attempt)
        branch.append(attempt.model_dump(mode="json"))
        if attempt.status != "OK":
            ev.require(reply["error"] is not None and attempt.output is None, "失败记录异常")
            raise study.ModelStop("FAILED_SAMPLE")
        ev.require(reply["error"] is None and attempt.output is not None, "成功记录异常")
        output = schema.model_validate_json(attempt.output)
        if check:
            check(output)
        return output

    try:
        with study.tracing_context(enabled=False, parent=False):
            for index, row in enumerate(schedule["pairs"]):
                sample = row["sample_id"]
                draft = None
                for group in ("ABC" if index % 2 == 0 else "ACB"):
                    branch = []
                    try:
                        state = study.graph(replay, sample.rsplit("/", 1)[0], group).invoke(
                            {"draft": draft} if draft else {})
                        available[sample + "/" + group] = {
                            "input": ev.inputs()[sample.rsplit("/", 1)[0]], "final": state["final"],
                            "draft": draft, "review": state.get("review")}
                        if group == "A":
                            draft = state["final"]
                    except study.ModelStop as exc:
                        ev.require(str(exc) == "FAILED_SAMPLE", "意见范围错误")
                    if group == "A":
                        row["draft"] = branch[0]
                        if draft is None:
                            break
                    else:
                        row[group] = branch
                complete += 1
    except Incomplete:
        pass
    ev.require(len(calls) == len(requests), "存在额外尝试")
    result = {"finished_pairs": complete, "statuses": dict(Counter(a.status for a in calls)),
              "input": sum(a.usage[0] for a in calls if a.usage),
              "output": sum(a.usage[1] for a in calls if a.usage),
              "physical": ev.cost(calls, schedule["rates"])}
    if complete == 18:
        if recovery is not None and not (folder / "runs.json").exists():
            ev.require(not stopped, "异常发送禁止汇总")
            ev.results(ev.Protocol.model_validate_json(json.dumps(schedule)))
            recovery.update(schedule=schedule)
            return result
        raw = (folder / "runs.json").read_bytes()
        ev.require(json.loads(raw) == schedule, "运行汇总不符")
        protocol = ev.Protocol.model_validate_json(raw)
        rows = ev.results(protocol)
        result["runs_sha256"] = study.digest(raw)
        result["groups"] = {}
        for group in ev.GROUPS:
            selected = [v for k, v in rows.items() if k.endswith("/" + group)]
            result["groups"][group] = {
                "valid": sum(v[-1].status == "OK" for v in selected),
                **ev.cost([a for v in selected for a in v], protocol.rates)}
    else:
        ev.require(not (folder / "runs.json").exists(), "材料不完整")
        result["next"] = pending
    result["available"] = len(available)
    if reviewed is not None:
        reviewed.update(available)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(audit(args.folder), ensure_ascii=False, indent=2))
    except (OSError, ValueError, KeyError, TypeError, study.ModelStop):
        raise SystemExit("无法核对实验记录，请检查是否存在未结算发送、缺失或不一致") from None
