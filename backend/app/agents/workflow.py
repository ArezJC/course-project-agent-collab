"""一次运行只编排一次获准动作。恢复时节点按输入引用读取 MySQL 已校验结果。"""
import hashlib
import json
import operator
from dataclasses import dataclass
from typing import Annotated, Callable, Protocol, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Send
from langsmith import tracing_context

from app.agents import requirements as srs
from app.common.schemas import StrictModel
from app.integrations.llm.metering import ModelStop
from app.modules.requirements.rules import attach
from app.modules.requirements.schemas import SCHEMA, Draft


@dataclass(frozen=True)
class Step:
    """节点身份和本轮的依据由服务端确定，不信任响应中的批次或角色。"""

    name: str
    role: str
    round: int
    batch: int = 0

    @property
    def key(self) -> str:
        return f"{self.name}/{self.round}/{self.batch}"


@dataclass(frozen=True)
class Opinion:
    batch: int
    round: int
    revision: int
    draft_hash: str
    result: srs.Review


class State(TypedDict, total=False):
    draft: Draft
    before: Draft
    round: int
    opinions: Annotated[list[Opinion], operator.add]
    rounds: list[dict]
    questions: list[str]
    status: str


class Assignment(TypedDict):
    draft: Draft
    batch: int
    round: int


class Call(Protocol):
    """节点只接收本次调用的受限资料和响应类型。"""

    def __call__[T: StrictModel](self, step: Step, prompt: str, data: dict,
                                schema: type[T], check: Callable[[T], None] | None) -> T: ...


def fingerprint(value: dict) -> str:
    """以稳定键序核对恢复前后的输入和结果。"""
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def check_batch(review: srs.Review, ids: list[str]) -> None:
    """同时限制逐项确认和问题引用的范围。"""
    if (review.checked_ids != ids or any(f.item_id not in ids for f in review.findings)
            or (review.verdict == "AGREE" and review.findings)
            or (review.verdict == "REVISE" and not review.findings)):
        raise ModelStop("INVALID_REVIEW")


def combine(opinions: list[Opinion], batches: list[list[str]], draft: Draft,
            version: int, number: int) -> srs.Review:
    """按服务端分批顺序合并，快批次不能覆盖缺批、重复、过期或跨稿结果。"""
    ordered = sorted(opinions, key=lambda item: item.batch)
    digest = fingerprint(draft.model_dump())
    expected = [i.id for i in draft.items]
    if (len(ordered) != len(batches) or expected[:4] != list(SCHEMA)
            or [i for b in batches for i in b] != expected):
        raise ModelStop("INVALID_REVIEW")
    for batch, (entry, ids) in enumerate(zip(ordered, batches, strict=True), 1):
        if (entry.batch, entry.round, entry.revision, entry.draft_hash) != (batch, number, version, digest):
            raise ModelStop("INVALID_REVIEW")
        check_batch(entry.result, ids)
    rows = [item.result for item in ordered]
    verdicts = {row.verdict for row in rows}
    verdict = next(v for v in ("ESCALATE", "REVISE", "AGREE") if v in verdicts)
    return srs.Review(checked_ids=expected, verdict=verdict,
                      summary=" / ".join(row.summary for row in rows),
                      findings=[finding for row in rows for finding in row.findings])


def write_draft(call: Call, source: dict, project, extra: dict, revision: bool,
                prompt: str = srs.WRITE) -> Draft:
    """主责生成或修订，条目标识及引用由服务端装配。"""
    step = Step("revise" if revision else "draft", "req_analyst", 2 if revision else 1)
    return call(step, prompt, {**source, **extra}, srs.Content, None).draft(project)


def review_batch(call: Call, data: dict, assigned: list[str], number: int, batch: int,
                 prompt: str, role: str = "arch_planner") -> srs.Review:
    """独立复核本批条目，校验返回的范围和结论。"""
    return call(Step("check", role, number, batch), prompt, data,
                srs.Review, lambda review: check_batch(review, assigned))


def execute(call: Call, project, answers: list, context: dict, *,
            size: int = 4, parallelism: int = 1) -> State:
    """追问、生成和复核沿用既有供应商契约。模型与凭据均不进入图状态。"""
    if not 1 <= size <= len(SCHEMA) or parallelism not in (1, 2):
        raise ModelStop("INVALID_CONFIG")
    source = srs.material(project, answers, context)
    version = context["version"]
    ids = [*SCHEMA, *(c["id"] for c in context.get("course", {}).get("criteria", []))]
    batches = [ids[i:i+size] for i in range(0, len(ids), size)]

    def ask(state: State) -> State:
        output = call(Step("ask", "req_analyst", 1), srs.ASK,
                      {k: v for k, v in source.items() if k in ("requirement", "course")}, srs.Questions, None)
        return {"questions": output.questions, "status": "NEEDS_HUMAN"}

    def write(state: State) -> State:
        revision = "draft" in state
        if revision:
            extra = {"draft": state["draft"].model_dump(),
                     "review": {k: state["rounds"][-1][k] for k in srs.Review.model_fields}}
        else:
            extra = context.get("reconsider", {})
        number = 2 if revision else 1
        draft = attach(write_draft(call, source, project, extra, revision), context.get("course"))
        return {"draft": draft, "before": state.get("before", draft), "round": number}

    def dispatch(state: State) -> list[Send]:
        return [Send("check", {"draft": state["draft"], "round": state["round"], "batch": i})
                for i in range(1, len(batches)+1)]

    def check(assignment: Assignment) -> State:
        batch, number = assignment["batch"], assignment["round"]
        assigned = batches[batch-1]
        draft = assignment["draft"].model_dump()
        prompt = srs.CHECK
        data = {**source, "draft": draft}
        if len(batches) > 1:
            data["assigned_ids"] = assigned
            prompt = prompt.replace('["F1","N1","A1","A2"]', json.dumps(assigned))
            prompt += "只复核 assigned_ids 所列条目，按给定顺序返回编号。"
        output = review_batch(call, data, assigned, number, batch, prompt)
        return {"opinions": [Opinion(batch, number, version, fingerprint(draft), output)]}

    def aggregate(state: State) -> State:
        number, draft = state["round"], state["draft"]
        review = combine([v for v in state["opinions"] if v.round == number],
                         batches, draft, version, number)
        records = [*state["rounds"], review.record(draft, version, number)]
        if review.verdict == "AGREE":
            status = "SUCCEEDED"
        elif number == 1 and review.verdict == "REVISE":
            status = "REVISE"
        else:
            status = "NEEDS_HUMAN"
        return {"rounds": records, "status": status}

    initial: State = {"rounds": [], "round": 1}
    entry = "ask" if context["ask"] else "draft"
    if "draft" in context:
        manual = Draft.model_validate(context["draft"])
        initial.update(draft=manual, before=manual)
        entry = "edited"
    with tracing_context(enabled=False, parent=False):
        graph = StateGraph(State)
        graph.add_node("ask", ask)
        graph.add_node("draft", write)
        graph.add_node("edited", lambda state: {"round": 1})
        graph.add_node("check", check)
        graph.add_node("aggregate", aggregate)
        graph.add_node("revise", write)
        graph.add_edge(START, entry)
        graph.add_edge("ask", END)
        for name in ("draft", "edited", "revise"):
            graph.add_conditional_edges(name, dispatch)
        graph.add_edge("check", "aggregate")
        graph.add_conditional_edges("aggregate", lambda s: "revise" if s["status"] == "REVISE" else END)
        return graph.compile().invoke(initial, {"max_concurrency": parallelism, "recursion_limit": 10})
