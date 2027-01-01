"""从正式 SRS 生成计划，再由需求角色逐批反查。仅返回候选和证据。"""
from datetime import date
from typing import Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from langsmith import tracing_context
from pydantic import Field

from app.agents.requirements import RULES
from app.agents.workflow import Call, Step
from app.common.schemas import StrictModel
from app.integrations.llm.metering import ModelStop
from app.modules.planning import rules
from app.modules.planning.schemas import Plan

WRITE = RULES + (
    "作为架构规划师，根据锁定的需求、验收标准、期限及可用工时给出精简可执行的方案。"
    "任务编号为T加正整数，工时2至8，日期按UTC日末，负责人只能选成员编号或null。"
    "每项标准要有对应检查和实际贡献，C编号检查文本须包含标准原文。硬依赖的契约引用为null。"
    "若附有反查意见，逐项修订。严格按以下结构返回，包含所有字段："
    '{"architecture":"架构","interface":"接口","contract_ref":"api-v1","tasks":['
    '{"id":"T1","title":"任务","type":"REPORT","delivery":"交付物","hours":3,'
    '"skills":["QA"],"assignee_id":null,"due_at":"YYYY-MM-DD","dependencies":[],'
    '"checks":[{"id":"T1-C1","item_id":"A1","text":"验证方法","contribution":"贡献"}]}]}'
    '。type 可为 SOURCE（delivery 为相对文件路径）或 REPORT。依赖格式'
    '{"task_id":"T1","kind":"HARD","contract_ref":null}，SOFT 依赖须引用接口契约。')
CHECK = RULES + (
    "作为需求分析师，按 assigned_ids 顺序逐项反查计划是否准确覆盖原标准、交付及验证证据。"
    "不得仅凭编号判断。按以下格式返回，checked_ids 恰好为本批编号。"
    '{"checked_ids":["A1"],"verdict":"AGREE","summary":"逐项依据与建议"}。'
    "遗漏或不足用 REVISE，须人工取舍用 ESCALATE，不代替组长派发。")


class Opinion(StrictModel):
    checked_ids: list[str] = Field(min_length=1, max_length=8)
    verdict: Literal["AGREE", "REVISE", "ESCALATE"]
    summary: str = Field(min_length=1, max_length=600)


class PlanState(TypedDict, total=False):
    draft: Plan
    before: Plan
    rounds: list[dict]
    opinions: list[list[dict]]
    errors: list[str]


def verify(opinion: Opinion, assigned: list[str]) -> None:
    if opinion.checked_ids != assigned:
        raise ModelStop("INVALID_REVIEW")


def write_plan(call: Call, data: dict, extra: dict, revision: bool, prompt: str = WRITE) -> Plan:
    """规划主责生成或修订完整任务方案。"""
    step = Step("revise" if revision else "draft", "arch_planner", 2 if revision else 1)
    return call(step, prompt, {**data, **extra}, Plan, None)


def review_batch(call: Call, frozen: dict, ids: list[str], draft: Plan, version: int,
                 number: int, batch: int, prompt: str = CHECK, role: str = "req_analyst") -> Opinion:
    """逐批反查规划交付与需求依据。"""
    answer = call(Step("check", role, number, batch), prompt,
                  {"srs": frozen, "assigned_ids": ids, "plan": draft.model_dump(),
                   "candidate_version": version}, Opinion, lambda r: verify(r, ids))
    verify(answer, ids)
    return answer


def execute(call: Call, context: dict) -> dict:
    """人工编辑只复核，模型首稿最多自动修订一次。"""
    frozen, people, version = context["source"], context["team"], context["version"]
    today = date.fromisoformat(context["today"])
    data = {"srs": frozen, "team": people, "today": context["today"], "candidate_version": version}
    if context.get("feedback"):
        data["feedback"] = context["feedback"]

    def write(state: PlanState) -> PlanState:
        revision = bool(state["rounds"])
        extra = {}
        if revision:
            extra = {"plan": state["draft"].model_dump(), "issues": state["errors"],
                     "feedback_by_batch": state["opinions"][-1]}
        draft = write_plan(call, data, extra, revision)
        return {"draft": draft, "before": state.get("before", draft)}

    def review(state: PlanState) -> PlanState:
        number = len(state["rounds"])+1
        draft = state["draft"]
        check = rules.review(draft, frozen, version, number)
        errors = rules.issues(draft, frozen, people, today)
        opinions = []
        for batch in check["batches"]:
            ids = batch["checked_ids"]
            errors.extend("MISSING "+k for k in batch["missing"])
            answer = review_batch(call, frozen, ids, draft, version, number, batch["batch"])
            opinions.append(answer.model_dump())
            if answer.verdict != "AGREE":
                errors.append(answer.verdict+" "+answer.summary)
        return {"rounds": [*state["rounds"], check], "errors": errors,
                "opinions": [*state["opinions"], opinions]}

    def after(state: PlanState) -> str:
        if (state["errors"] and not context.get("edit") and len(state["rounds"]) == 1
                and all(r["verdict"] != "ESCALATE" for r in state["opinions"][-1])):
            return "revise"
        return END

    initial: PlanState = {"rounds": [], "opinions": []}
    if context.get("edit"):
        draft = Plan.model_validate(context["edit"])
        initial.update(draft=draft, before=draft)
    with tracing_context(enabled=False, parent=False):
        graph = StateGraph(PlanState)
        graph.add_node("draft", write)
        graph.add_node("review", review)
        graph.add_node("revise", write)
        graph.add_edge(START, "review" if "draft" in initial else "draft")
        graph.add_edge("draft", "review")
        graph.add_edge("revise", "review")
        graph.add_conditional_edges("review", after)
        final = graph.compile().invoke(initial, {"recursion_limit": 8})
    proof = {"mode": "REAL", "author": "arch_planner", "before": final["before"].model_dump(),
             "rounds": final["rounds"], "opinions": final["opinions"]}
    return {"draft": final["draft"].model_dump(), "review": proof, "errors": final["errors"]}


def validate(draft: Plan, frozen: dict, version: int, proof: dict) -> None:
    """派发前按同一份 SRS 和两次稿件重算映射，逐批检查反查意见。"""
    rounds = proof["rounds"]
    before = Plan.model_validate(proof["before"])
    if (proof["mode"] != "REAL" or proof["author"] != "arch_planner" or len(rounds) not in (1, 2)
            or len(proof["opinions"]) != len(rounds) or (len(rounds) == 1 and draft != before)):
        raise ValueError
    for n, record in enumerate(rounds, 1):
        last = n == len(rounds)
        if record != rules.review(draft if last else before, frozen, version, n):
            raise ValueError
        for batch, raw in zip(record["batches"], proof["opinions"][n-1], strict=True):
            opinion = Opinion.model_validate(raw)
            if (opinion.checked_ids != batch["checked_ids"] or opinion.verdict == "ESCALATE"
                    or (last and (opinion.verdict != "AGREE" or batch["missing"]))):
                raise ValueError
