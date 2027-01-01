"""报告审查与本人整改各运行独立子图，模型不能裁决或触发其他角色。"""
from typing import Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from langsmith import tracing_context
from pydantic import Field

from app.agents.requirements import RULES, Short
from app.agents.workflow import Call, Step
from app.common.schemas import StrictModel
from app.integrations.llm.metering import ModelStop

REVIEW = RULES + (
    '作为质量审查员，按 checks 原顺序核对每项。仅引用 snippets 中的 section 原名。'
    '每项 observation 取 SUPPORT（有具体支持）、CONTRADICT（有明确反证）、UNKNOWN（证据不足）。'
    '自述通过不能代替数据。说明缺口与可复验的整改办法，不能裁决任务或声称已运行。'
    '格式 {"findings":[{"check_id":"T4-C1","section":"环境","observation":"UNKNOWN",'
    '"reason":"依据","suggestion":"整改和核验办法"}]}。每个字段不超过 180 字。')
HELP = RULES + (
    '作为开发辅助，只围绕选中的一项报告整改给出参考、原理和复查方法，'
    '不编造实测数据，不代写完整报告，不执行或代交。原样返回对应 check_id。'
    '格式 {"check_id":"T4-C1","reference":"参考步骤","explanation":"说明限制",'
    '"verification":"可操作的验证方法"}。每个字段不超过 300 字。')


class Finding(StrictModel):
    check_id: Short
    section: Short
    observation: Literal["SUPPORT", "CONTRADICT", "UNKNOWN"]
    reason: Short
    suggestion: Short


class Findings(StrictModel):
    findings: list[Finding] = Field(min_length=1, max_length=32)


class Reference(StrictModel):
    check_id: Short
    reference: Short
    explanation: Short
    verification: Short


class State(TypedDict, total=False):
    output: dict


def validate(output: Findings | Reference, data: dict) -> None:
    """拒绝错项、漏项、重复和伪造的章节，位置由服务端查表。"""
    if isinstance(output, Reference):
        if output.check_id != data["check"]["check_id"]:
            raise ModelStop("INVALID_REVIEW")
        return
    sections = {part["section"] for part in data["snippets"]}
    if ([item.check_id for item in output.findings] != [c["check_id"] for c in data["checks"]]
            or any(item.section not in sections for item in output.findings)):
        raise ModelStop("INVALID_REVIEW")


def execute(call: Call, action: str, data: dict) -> dict:
    """每次仅执行已获准的一个角色，追踪和工具调用关闭。"""
    if action == "REVIEW_REPORT":
        step, prompt, schema = Step("review", "quality_reviewer", 1), REVIEW, Findings
    elif action == "ASSIST":
        step, prompt, schema = Step("assist", "dev_assistant", 1), HELP, Reference
    else:
        raise ModelStop("MODEL_SCOPE")

    def generate(_: State) -> State:
        result = call(step, prompt, data, schema, lambda value: validate(value, data))
        validate(result, data)
        return {"output": result.model_dump()}

    with tracing_context(enabled=False, parent=False):
        graph = StateGraph(State)
        graph.add_node(step.name, generate)
        graph.add_edge(START, step.name)
        graph.add_edge(step.name, END)
        return graph.compile().invoke({})["output"]
