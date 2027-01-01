"""本地样例。规则只检查条目结构、引用和冲突分支的覆盖，语义由组长核对。"""
import hashlib
import json

from fastapi import HTTPException

from app.modules.requirements.schemas import SCHEMA, Draft, Item


def candidate(project, result) -> Draft:
    answers = result["answers"]
    source = project.initial_requirement.strip()
    if result["missing_questions"] or len(answers) != (2 if source else 3):
        raise HTTPException(409, "INCOMPLETE_DRAFT")
    goal = source or answers[0]["answer"]
    texts = {"F1": goal, "N1": answers[-2]["answer"], "A1": answers[-1]["answer"]}
    return Draft(title=project.title, scope=goal, missing_questions=[], items=[
        Item(id=k, kind=SCHEMA[k][0], text=v, related_ids=SCHEMA[k][1]) for k, v in texts.items()
    ])


def attach(draft: Draft, origin: dict | None) -> Draft:
    """课程条目只能由立项快照生成，编辑请求仍只允许原四项。"""
    if origin:
        draft.items.extend(Item(**entry, kind="ACCEPTANCE", related_ids=["F1", "N1"])
                           for entry in origin["criteria"])
    return draft


def verify_origin(origin: dict | None, title: str, scope: str, criteria: dict) -> None:
    actual = {k: v for k, v in criteria.items() if k.startswith("C")}
    expected = {i["id"]: i["text"] for i in origin["criteria"]} if origin else {}
    if actual != expected or (origin and (title != origin["title"] or scope != origin["requirements"])):
        raise HTTPException(409, "INVALID_COVERAGE")


def planner_check(draft: Draft, version: int, round_no: int) -> dict:
    """规划角色按服务端固定的必查集合复核，不接受客户端提供的意见。"""
    ids = [i.id for i in draft.items]
    if (draft.missing_questions or len(set(ids)) != len(ids)
            or not {"F1", "N1", "A1"}.issubset(ids)
            or any((i.kind, i.related_ids) != SCHEMA.get(i.id, SCHEMA["A1"]) for i in draft.items)):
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
                       ("功能、约束和课程标准的引用齐全。请逐条核对验收条件。" if len(ids) > 4 else
                        "功能、约束和两项验收的引用齐全。请人工核对规则与预期是否一致。")}


def review(draft, version, changes=None, feedback=None) -> tuple[dict, dict]:
    original = draft.model_dump()
    if changes:
        for item in draft.items:
            if item.id in changes:
                item.text = changes[item.id]
        if "A2" in changes and not any(i.id == "A2" for i in draft.items):
            draft.items.insert(3, Item(id="A2", kind="ACCEPTANCE", related_ids=["F1", "N1"],
                                    text=changes["A2"]))
        if draft.model_dump() == original:
            raise HTTPException(422, "NO_CHANGE")
    rounds = [planner_check(draft, version, 1)]
    if rounds[0]["verdict"] == "REVISE":
        draft.items.insert(3, Item(id="A2", kind="ACCEPTANCE", related_ids=["F1", "N1"],
                                text="模拟两人同时提交，按 N1 分别核对另一方看到的提示与操作后的有效记录。"))
        rounds.append(planner_check(draft, version, 2))
    evidence = {"mode": "SAMPLE", "author": "req_analyst", "before": original,
                "rounds": rounds, "feedback": feedback}
    validate_review(draft, version, evidence)
    return draft.model_dump(), evidence


def validate_review(draft: Draft, version: int, evidence: dict) -> None:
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


def markdown(draft: Draft, version: int, mode: str = "SAMPLE") -> str:
    # 原始输入只作为普通文本，禁止写入可执行 HTML 或外链图片。
    def plain(value) -> str:
        return "\n".join("    " + line for line in value.expandtabs(4).splitlines())

    source = "DeepSeek 复核" if mode == "REAL" else "本地样例"
    lines = [f"# 需求规格说明书 v{version}", source + " · 组长已确认", "## 项目", plain(draft.title),
             "## 范围", plain(draft.scope)]
    for item in draft.items:
        refs = " · 关联 " + "、".join(item.related_ids) if item.related_ids else ""
        lines.extend([f"## {item.id} · {item.kind}{refs}", plain(item.text)])
    return "\n\n".join(lines) + "\n"
