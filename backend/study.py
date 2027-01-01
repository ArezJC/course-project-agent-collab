"""单独授权的固定三案例实验。运行材料仅保存于仓库外的私有新目录。"""
import argparse
import hashlib
import json
import os
import time
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Callable, TypedDict
from uuid import uuid4

from langgraph.graph import END, START, StateGraph
from langsmith import tracing_context
from pydantic import ValidationError

import evaluation as ev
from app.agents import planning, requirements, workflow
from app.agents.versions import VERSIONS
from app.common.schemas import StrictModel
from app.core import local_env
from app.integrations.llm import provider
from app.integrations.llm.metering import ModelStop

ROOT = Path(__file__).resolve().parents[1]
RUBRIC = ROOT / "docs/development/study-rubric.md"
VERSION = "abc-v1"
ROLES = {"req_analyst": "需求分析师", "arch_planner": "架构规划师"}
WRITE_SRS = requirements.RULES + (
    '作为需求分析师，依据输入和已有意见写精简规格。未决点明确写出待澄清问题，不编造答案。'
    '只输出 {"F1":"功能","N1":"约束和待澄清问题","A1":"正常验收场景","A2":"边界验收场景"}。'
    '每项一至两句。修订时保留正确内容。')
WRITE_PLAN = planning.WRITE + (
    "以输入为准，给出两至三项精简任务，每项一个检查即可。未指定标准编号时用 A1 映射输入，"
    "未指定负责人用 null，示例工期从 2027-01-01 起。修订时保留正确内容。")
CHECK_SRS = requirements.RULES + (
    "作为独立{role}，核对输入、未决问题、规则和验收的可执行性。"
) + requirements.CHECK[requirements.CHECK.index("格式 "):]
CHECK_PLAN = planning.CHECK.replace("作为需求分析师", "作为独立{role}")
SAMPLING = "服务端默认采样，非思考，非流式，JSON，max_tokens=2048"


class State(TypedDict, total=False):
    draft: dict
    review: dict
    final: dict


def graph(call: workflow.Call, key: str, branch: str):
    """A 只起草。B/C 从同一原稿各自开始，每组独立复核一次、主责修订一次。"""
    text = ev.inputs()[key]
    srs = key.endswith("/requirements")
    project = SimpleNamespace(title=key.split("/")[0], initial_requirement=text)
    source = {"requirement": text, "answers": []} if srs else {"srs": {"input": text}}
    author, other = ("req_analyst", "arch_planner") if srs else ("arch_planner", "req_analyst")
    role = author if branch == "B" else other

    def write(state: State) -> State:
        revision = branch != "A"
        extra = {}
        if srs:
            if revision:
                extra = {"draft": state["draft"], "review": state["review"]}
            result = workflow.write_draft(call, source, project, extra, revision, WRITE_SRS)
        else:
            if revision:
                extra = {"plan": state["draft"], "feedback_by_batch": [state["review"]]}
            result = planning.write_plan(call, source, extra, revision, WRITE_PLAN)
        return {"final": result.model_dump()}

    def review(state: State) -> State:
        prompt = (CHECK_SRS if srs else CHECK_PLAN).replace("{role}", ROLES[role])
        if srs:
            answer = workflow.review_batch(call, {**source, "draft": state["draft"]},
                                           list(workflow.SCHEMA), 1, 1, prompt, role)
        else:
            plan = planning.Plan.model_validate(state["draft"])
            answer = planning.review_batch(call, source["srs"], ["A1"], plan, 1, 1, 1, prompt, role)
        return {"review": answer.model_dump()}

    builder = StateGraph(State)
    if branch == "A":
        builder.add_node("drafting", write)
        builder.add_edge(START, "drafting")
        builder.add_edge("drafting", END)
    else:
        builder.add_node("check", review)
        builder.add_node("revise", write)
        builder.add_edge(START, "check")
        builder.add_edge("check", "revise")
        builder.add_edge("revise", END)
    return builder.compile()


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


@dataclass
class Experiment:
    """逐次预留，写入发送前请求摘要后才外联。未知发送或供应商拒绝停止全批。"""

    folder: Path
    cfg: provider.Provider
    transport: Callable[[provider.Provider, bytes, float], provider.Reply]
    spent: int = 0
    sent: int = 0

    def branch(self, sample: str, group: str, draft: dict | None = None) -> tuple[list, dict | None]:
        calls = []

        def call[T: StrictModel](step: workflow.Step, prompt: str, data: dict, schema: type[T],
                                 check: Callable[[T], None] | None) -> T:
            cfg = self.cfg
            body = provider.payload(cfg, prompt, data)
            reserved = len(body) + 512 + cfg.max_output
            ev.require(self.sent < 90 and self.spent + reserved <= min(cfg.limits), "调用或用量上限")
            rid = uuid4().hex
            self.sent += 1
            event = {"sample": sample, "group": group, "step": step.key, "role": step.role,
                     "run_id": rid, "reserved": reserved, "request_sha256": digest(body),
                     "input_sha256": workflow.fingerprint(data), "prompt_sha256": digest(prompt.encode())}
            ev.save(self.folder / f"{self.sent:02}-request.json", event)
            start = time.monotonic_ns()
            reply = self.transport(cfg, body, cfg.timeout)
            elapsed = (time.monotonic_ns() - start) // 1_000_000
            error = reply.error
            usage = (0, 0) if error == "NOT_SENT" else reply.usage
            self.spent += reserved if usage is None else sum(usage)
            value = None
            if not error:
                try:
                    value = schema.model_validate_json(reply.content)
                    material = value.model_dump_json()
                    if provider.SENSITIVE.search(material) or (cfg.secret and cfg.secret in material):
                        raise ModelStop("SENSITIVE_OUTPUT")
                    if check:
                        check(value)
                except (ValidationError, ModelStop, ValueError):
                    value, error = None, "INVALID_OUTPUT"
            status = {"INCOMPLETE_OUTPUT": "TRUNCATED", "NOT_SENT": "UNSENT",
                      "PROVIDER_TIMEOUT": "TIMEOUT"}.get(error, "FAILED" if error else "OK")
            attempt = ev.Attempt(run_id=rid, elapsed_ms=elapsed, first_ms=None, reserved=reserved,
                                 usage=usage, status=status, output=value.model_dump_json() if value else None)
            calls.append(attempt)
            ev.save(self.folder / f"{self.sent:02}-result.json",
                    {"error": error, "attempt": attempt.model_dump()})
            if (usage is None or sum(usage) > reserved or
                    error not in (None, "INVALID_OUTPUT", "INCOMPLETE_OUTPUT")):
                raise RuntimeError(error or "METERING_UNKNOWN")
            if value is None:
                raise ModelStop("FAILED_SAMPLE")
            return value

        try:
            with tracing_context(enabled=False, parent=False):
                state = graph(call, sample.rsplit("/", 1)[0], group).invoke({"draft": draft} if draft else {})
            return calls, state["final"]
        except ModelStop as exc:
            if str(exc) != "FAILED_SAMPLE":
                raise
            return calls, None

    def run(self) -> None:
        """在外发前冻结清单、图和协议，保留失败和逐次调用的独立依据。"""
        cfg = self.cfg
        ev.require(not self.folder.resolve().is_relative_to(ROOT), "禁用仓库内目录")
        self.folder.mkdir(mode=0o700)
        ev.save(self.folder / "inputs.json", ev.inputs())
        rubric = RUBRIC.read_bytes()
        with (self.folder / "rubric.md").open("xb") as stream:
            stream.write(rubric)
        protocol = ev.template()
        protocol.update(model=cfg.model, prompt_version=VERSION, sampling=SAMPLING,
                        rates=[str(cfg.input_price), str(cfg.output_price)],
                        extra_budget=2 * (cfg.max_input + cfg.max_output))
        ev.save(self.folder / "protocol.json", {
            "schedule": protocol, "roles": {k: VERSIONS[k] for k in ROLES},
            "limits": cfg.limits, "price_version": cfg.price_version, "rubric_sha256": digest(rubric),
            "sources": {Path(path).name: digest(Path(path).read_bytes()) for path in
                        (__file__, ev.__file__, workflow.__file__, planning.__file__,
                         requirements.__file__, provider.__file__)}})
        for i, pair in enumerate(protocol["pairs"]):
            sample = pair["sample_id"]
            first, draft = self.branch(sample, "A")
            pair["draft"] = first[0].model_dump()
            if draft:
                for group in ("BC" if i % 2 == 0 else "CB"):
                    calls, _ = self.branch(sample, group, draft)
                    pair[group] = [a.model_dump() for a in calls]
            print(sample, self.sent, self.spent, flush=True)
        parsed = ev.Protocol.model_validate_json(json.dumps(protocol))
        ev.results(parsed)
        ev.save(self.folder / "runs.json", protocol)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--deepseek-study", required=True, action="store_true")
    args = parser.parse_args()
    values = local_env.load(local_env.ENV_FILE, deepseek=True)
    os.environ.update(values)
    cfg = provider.Provider.load()
    if cfg is None:
        raise ValueError("缺少服务配置")
    Experiment(args.folder, cfg, provider.send).run()


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, ModelStop) as exc:
        raise SystemExit(f"实验已停止（{type(exc).__name__}），请先核对本地记录，禁止自动重发") from None
