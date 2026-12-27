"""本地样例。规则只检查条目结构、引用和冲突分支的覆盖，语义由组长核对。"""
import hashlib
import json
from typing import Annotated, Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=12000)]
ItemId = Literal["F1", "N1", "A1", "A2"]
SCHEMA = {
    "F1": ("FUNCTIONAL", []),
    "N1": ("CONSTRAINT", ["F1"]),
    "A1": ("ACCEPTANCE", ["F1", "N1"]),
    "A2": ("ACCEPTANCE", ["F1", "N1"]),
}


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)


class Decision(StrictModel):
    draft_version: int = Field(gt=0)
    decision: Literal["ACCEPT", "REJECT"]
    feedback: str | None = Field(default=None, min_length=1, max_length=4000)

    @model_validator(mode="after")
    def validate_feedback(self):
        if (self.decision == "REJECT") != (self.feedback is not None):
            raise ValueError("仅驳回时需要填写理由")
        return self


class Revision(StrictModel):
    model: Literal["deepseek-flash"] | None = None
    draft_version: int = Field(gt=0)
    changes: dict[ItemId, Text] = Field(min_length=1, max_length=4)


class Item(StrictModel):
    id: ItemId
    kind: str
    text: Text
    related_ids: list[ItemId]


class Draft(StrictModel):
    title: str = Field(min_length=1, max_length=160)
    scope: Text
    items: list[Item]
    missing_questions: list[str]


def candidate(project, result):
    answers = result["answers"]
    source = project.initial_requirement.strip()
    if result["missing_questions"] or len(answers) != (2 if source else 3):
        raise HTTPException(409, "INCOMPLETE_DRAFT")
    goal = source or answers[0]["answer"]
    texts = {"F1": goal, "N1": answers[-2]["answer"], "A1": answers[-1]["answer"]}
    return Draft(title=project.title, scope=goal, missing_questions=[], items=[
        Item(id=k, kind=SCHEMA[k][0], text=v, related_ids=SCHEMA[k][1]) for k, v in texts.items()
    ])


def planner_check(draft, version, round_no):
    """规划角色按服务端固定的必查集合复核，不接受客户端提供的意见。"""
    ids = [i.id for i in draft.items]
    if (draft.missing_questions or len(set(ids)) != len(ids)
            or not {"F1", "N1", "A1"}.issubset(ids)
            or any((i.kind, i.related_ids) != SCHEMA[i.id] for i in draft.items)):
        raise HTTPException(409, "INCOMPLETE_DRAFT")
    revise = "A2" not in ids
    findings = []
    if revise:
        findings.append({"item_id": "N1", "source_ids": ["N1", "A1"],
                         "issue": "冲突规则缺少独立的验收条目。", "suggestion": "补充另一方的提示和记录变化。"})
    content = json.dumps(draft.model_dump(), sort_keys=True).encode()
    return {"role": "arch_planner", "candidate_version": version, "round": round_no,
            "draft_sha256": hashlib.sha256(content).hexdigest(),
            "checked_ids": ids, "verdict": "REVISE" if revise else "AGREE", "findings": findings,
            "summary": "需补充冲突分支的验收条件。" if revise else
                       "功能、约束和两项验收的引用齐全。请人工核对规则与预期是否一致。"}


def review(draft, version, changes=None, feedback=None):
    original = draft.model_dump()
    if changes:
        for item in draft.items:
            if item.id in changes:
                item.text = changes[item.id]
        if "A2" in changes and not any(i.id == "A2" for i in draft.items):
            draft.items.append(Item(id="A2", kind="ACCEPTANCE", related_ids=["F1", "N1"],
                                    text=changes["A2"]))
        if draft.model_dump() == original:
            raise HTTPException(422, "NO_CHANGE")
    rounds = [planner_check(draft, version, 1)]
    if rounds[0]["verdict"] == "REVISE":
        draft.items.append(Item(id="A2", kind="ACCEPTANCE", related_ids=["F1", "N1"],
                                text="模拟两人同时提交，按 N1 分别核对另一方看到的提示与操作后的有效记录。"))
        rounds.append(planner_check(draft, version, 2))
    evidence = {"mode": "SAMPLE", "author": "req_analyst", "before": original,
                "rounds": rounds, "feedback": feedback}
    validate_review(draft, version, evidence)
    return draft.model_dump(), evidence


def validate_review(draft, version, evidence):
    rounds = evidence.get("rounds")
    if (not isinstance(rounds, list) or len(rounds) not in (1, 2)
            or evidence.get("mode") != "SAMPLE" or evidence.get("author") != "req_analyst"
            or rounds[-1] != planner_check(draft, version, len(rounds))
            or rounds[-1]["verdict"] != "AGREE"):
        raise HTTPException(409, "INCOMPLETE_DRAFT")
    if len(rounds) == 2:
        first = planner_check(Draft.model_validate(evidence["before"]), version, 1)
        if rounds[0] != first or first["verdict"] != "REVISE":
            raise HTTPException(409, "INCOMPLETE_DRAFT")


def markdown(draft, version, mode="SAMPLE"):
    # 原始输入只作为普通文本，禁止写入可执行 HTML 或外链图片。
    def plain(value):
        return "\n".join("    " + line for line in value.expandtabs(4).splitlines())

    source = "DeepSeek 复核" if mode == "REAL" else "本地样例"
    lines = [f"# 需求规格说明书 v{version}", source + " · 组长已确认", "## 项目", plain(draft.title),
             "## 范围", plain(draft.scope)]
    for item in draft.items:
        refs = " · 关联 " + "、".join(item.related_ids) if item.related_ids else ""
        lines.extend([f"## {item.id} · {item.kind}{refs}", plain(item.text)])
    return "\n\n".join(lines) + "\n"
