"""督导可单向咨询规划一次。验收汇总只解释已核对的逐项差异。"""
from typing import Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from langsmith import tracing_context
from pydantic import Field

from app.agents.requirements import RULES, Short
from app.agents.workflow import Call, Step
from app.common.schemas import StrictModel
from app.integrations.llm.metering import ModelStop

ROLES = {"EXPLAIN_RISKS": "progress_supervisor", "WEEKLY_BRIEF": "progress_supervisor",
         "ASSESS_ACCEPTANCE": "quality_reviewer"}
EXPLAIN = RULES + (
    '作为进度督导，按 risks 顺序逐条解释影响和可操作建议，准确引用任务及前置编号。'
    '不改派或改变状态。每项不超过100字。格式 {"explanations":[{"risk_id":1,"advice":"影响和建议"}]}。')
CONSULT = RULES + (
    '作为架构规划师，依据督导解释，仅对所列阻塞按顺序说明前置影响、可并行准备的工作和调整建议。'
    '禁止绕过依赖、直接改派或要求再咨询。每项不超过100字。'
    '格式 {"consultations":[{"risk_id":1,"advice":"给组长的建议"}]}。')
BRIEF = RULES + (
    '作为进度督导，根据本周通过、当前待处理任务和风险事实写简短周报。仅引用提供的编号，'
    '不推断站外进度，不替组长做决定。格式 {"summary":"本周进展和局限","next_steps":"下周建议"}。')
ASSESS = RULES + (
    '作为质量审查员，按 comparisons 原顺序逐项原样返回 item_id、task_id、difference。'
    '请说明任务证据与集成差异和教师应核验的内容。MISSING 表示交付路径缺失，必须明确指出缺失；'
    'CHANGED 表示内容变化，UNCHANGED 仅表示内容一致，REPORT 表示核对报告，不涉及源码。'
    '不能宣称执行测试、裁决或归档。每项不超过100字。'
    '格式 {"findings":[{"item_id":"A1","task_id":"T1","difference":"MISSING","note":"差异及核验建议"}]}。')


class Advice(StrictModel):
    risk_id: int = Field(gt=0)
    advice: Short


class Explanations(StrictModel):
    explanations: list[Advice] = Field(min_length=1, max_length=128)


class Consultations(StrictModel):
    consultations: list[Advice] = Field(min_length=1, max_length=128)


class Brief(StrictModel):
    summary: Short
    next_steps: Short


class Finding(StrictModel):
    item_id: Short
    task_id: Short
    difference: Literal["MISSING", "CHANGED", "UNCHANGED", "REPORT"]
    note: Short


class Assessment(StrictModel):
    findings: list[Finding] = Field(min_length=1, max_length=512)


class State(TypedDict, total=False):
    output: dict


def validate(output: StrictModel, data: dict) -> None:
    """风险、任务、验收项与差异均须精确对应，证据编号由服务端绑定。"""
    if isinstance(output, Assessment):
        keys = ("item_id", "task_id", "difference")
        if ([f.model_dump(include=set(keys)) for f in output.findings]
                != [{k: c[k] for k in keys} for c in data["comparisons"]]):
            raise ModelStop("INVALID_REVIEW")
    elif isinstance(output, (Explanations, Consultations)):
        rows = output.explanations if isinstance(output, Explanations) else output.consultations
        if [r.risk_id for r in rows] != [r["risk_id"] for r in data["risks"]]:
            raise ModelStop("INVALID_REVIEW")


def execute(call: Call, action: str, data: dict) -> dict:
    """只依据规则阻塞选择一次咨询，模型回复不能自行选择工具或追加节点。"""
    if action == "EXPLAIN_RISKS":
        name, prompt, schema = "explain", EXPLAIN, Explanations
    elif action == "WEEKLY_BRIEF":
        name, prompt, schema = "weekly", BRIEF, Brief
    elif action == "ASSESS_ACCEPTANCE":
        name, prompt, schema = "assess", ASSESS, Assessment
    else:
        raise ModelStop("MODEL_SCOPE")
    blocked = [r for r in data.get("risks", []) if r["kind"] == "BLOCKED"]

    def generate(_: State) -> State:
        result = call(Step(name, ROLES[action], 1), prompt, data, schema, lambda v: validate(v, data))
        return {"output": result.model_dump()}

    def consult(state: State) -> State:
        output = state["output"]
        reasons = {e["risk_id"]: e["advice"] for e in output["explanations"]}
        material = {"risks": [dict(r, explanation=reasons[r["risk_id"]]) for r in blocked]}
        result = call(Step("consult", "arch_planner", 1), CONSULT, material, Consultations,
                      lambda v: validate(v, material))
        return {"output": {**output, **result.model_dump()}}

    with tracing_context(enabled=False, parent=False):
        graph = StateGraph(State)
        graph.add_node(name, generate)
        graph.add_edge(START, name)
        if name == "explain" and blocked:
            graph.add_node("consult", consult)
            graph.add_edge(name, "consult")
            graph.add_edge("consult", END)
        else:
            graph.add_edge(name, END)
        return graph.compile().invoke({})["output"]
