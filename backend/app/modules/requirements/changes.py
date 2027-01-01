"""开发期变更。正式需求、受影响计划、检查项与任务状态一起切换。"""
import json
from datetime import date, datetime, time
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request
from pydantic import Field
from sqlalchemy import Connection, Engine, text

from app.agents.versions import freeze, pin
from app.common.clock import now
from app.common.commands import Command, event
from app.common.schemas import StrictModel
from app.integrations.llm.provider import SENSITIVE
from app.modules.auth.service import transaction
from app.modules.collaboration.schemas import Identifier, Reason
from app.modules.collaboration.tasks import development
from app.modules.planning import repository, rules as planner
from app.modules.planning.schemas import Plan
from app.modules.planning.service import documents
from app.modules.progress.inspections import scan
from app.modules.projects.repository import leader_project, origin
from app.modules.requirements import rules
from app.modules.requirements.impact import Specification, Structure, delta, forecast, validate_entries
from app.modules.requirements.schemas import ItemId


class Change(StrictModel):
    requirement_version: Identifier
    plan_version: Identifier
    item_id: ItemId
    kind: Literal["PROMPT", "RULE"]
    replacement: str = Field(min_length=1, max_length=400)
    reason: Reason


class Resolution(StrictModel):
    decision: Literal["ACCEPT", "CANCEL"]
    impact: list[str] = Field(max_length=256)


PROMPT_LABEL = "\n界面提示："


def update_prompt(check_text: str, before: str, replacement: str) -> str:
    """只替换上次随 A2 写入的提示，保留检查正文中的并发和取证条件。"""
    _, label, previous = before.partition(PROMPT_LABEL)
    original = check_text.removesuffix(label + previous)
    updated = original + PROMPT_LABEL + replacement
    if len(updated) > 500:
        raise HTTPException(422, "INPUT_LIMIT")
    return updated


def baseline(conn: Connection, pid: int) -> tuple[int, int, Specification, Plan]:
    row = conn.execute(text("""
        SELECT v.requirement_version,v.version,s.draft AS spec,g.draft AS plan
        FROM plan_versions v JOIN requirement_versions r
            ON r.project_id=v.project_id AND r.version=v.requirement_version
        JOIN workflow_gates s ON s.project_id=r.project_id AND s.id=r.gate_id
        JOIN workflow_gates g ON g.project_id=v.project_id AND g.id=v.gate_id
        WHERE v.project_id=:p ORDER BY v.version DESC LIMIT 1
    """), {"p": pid}).mappings().first()
    if not row:
        raise HTTPException(409, "PLAN_CHANGED")
    return (row.requirement_version, row.version, Specification.model_validate_json(row.spec),
            Plan.model_validate_json(row.plan))


def affected(plan: Plan, change: Change) -> set[str]:
    """文案变更保留接口与数据规则，其余规则变更按全部映射保守重验。"""
    if change.kind == "RULE":
        return {t.id for t in plan.tasks}
    if change.item_id != "A2":
        raise HTTPException(422, "INVALID_INPUT")
    targets = {t.id for t in plan.tasks if any(c.item_id == "A2" for c in t.checks)
               and (t.type == "REPORT" or "Vue" in t.skills or t.delivery.endswith(".vue"))}
    if not targets:
        return {t.id for t in plan.tasks}
    for _ in plan.tasks:
        downstream = {t.id for t in plan.tasks if any(d.task_id in targets for d in t.dependencies)}
        if downstream <= targets:
            break
        targets.update(downstream)
    return targets


def current_tasks(conn: Connection, pid: int, number: int, plan: Plan) -> list[dict]:
    rows = conn.execute(text("""
        SELECT task_id,task_version,status,assignee_id,plan_version FROM tasks
        WHERE project_id=:p AND plan_version=:v ORDER BY task_id
    """), {"p": pid, "v": number}).mappings().all()
    current = {r.task_id: r.assignee_id for r in rows}
    if current.keys() != {t.id for t in plan.tasks}:
        raise HTTPException(409, "PLAN_CHANGED")
    for t in plan.tasks:
        t.assignee_id = current[t.id]
    return [dict(r) for r in rows]


def propose(conn: Connection, project, body: Change | Structure) -> dict:
    pid = project.id
    version, number, original, old = baseline(conn, pid)
    if (version, number) != (body.requirement_version, body.plan_version):
        raise HTTPException(409, "PLAN_CHANGED")
    if SENSITIVE.search(body.model_dump_json()):
        raise HTTPException(422, "INVALID_INPUT")
    states = current_tasks(conn, pid, number, old)
    people = repository.team(conn, project)
    done = {r["task_id"] for r in states if r["status"] == "DONE"}
    today = now().date()
    spec = original.model_copy(deep=True)
    if isinstance(body, Structure):
        spec.items = body.items
        plan = body.plan
        before = f"{len(original.items)} 项需求 · {len(old.tasks)} 项任务"
        after = f"{len(spec.items)} 项需求 · {len(plan.tasks)} 项任务"
        diff, impact = delta(original, spec, old, plan)
        prior = {t.id: t for t in old.tasks}
        for task in plan.tasks:
            if task.id in prior:
                prev = prior[task.id]
                if prev.assignee_id != task.assignee_id or prev.type != task.type:
                    raise HTTPException(409, "PLAN_CHANGED")
            if (task.id not in prior or task.due_at != prior[task.id].due_at) and task.due_at < today.isoformat():
                raise HTTPException(422, "DEADLINE")
        added = {i.id for i in spec.items} - {i.id for i in original.items}
        if ((added and added.intersection(conn.scalars(text(
                "SELECT DISTINCT item_id FROM requirement_items WHERE project_id=:p"), {"p": pid})))
                or set(diff["added"]).intersection(conn.scalars(text(
                    "SELECT task_id FROM tasks WHERE project_id=:p"), {"p": pid}))):
            raise HTTPException(409, "PLAN_CHANGED")
    else:
        item = next((i for i in spec.items if i.id == body.item_id), None)
        if not item:
            raise HTTPException(422, "INVALID_INPUT")
        before = item.text
        after = body.replacement
        if body.kind == "PROMPT":
            after = before.partition(PROMPT_LABEL)[0] + PROMPT_LABEL + body.replacement
        if len(after) > 12000:
            raise HTTPException(422, "INPUT_LIMIT")
        if before == after:
            raise HTTPException(422, "NO_CHANGE")
        item.text = after
        plan = old.model_copy(deep=True)
        impact = affected(plan, body)
        for task in plan.tasks:
            if task.id not in impact:
                continue
            for check in task.checks:
                if body.kind == "PROMPT" and check.item_id == body.item_id:
                    check.text = update_prompt(check.text, before, body.replacement)
                elif body.kind == "RULE" and not check.item_id.startswith("C") and (
                        check.item_id == body.item_id or body.item_id in ("F1", "N1")):
                    check.text = f"{check.contribution[:70]} · {body.item_id} · {body.replacement}"
        diff, _ = delta(original, spec, old, plan)
    proof = validate_entries(spec, original, version+1)
    criteria = {i.id: i.text for i in spec.items if i.kind == "ACCEPTANCE"}
    course = origin(conn, pid)
    rules.verify_origin(course, spec.title, spec.scope, criteria)
    source = {"criteria": criteria, "version": version+1}
    if course:
        source["deadline"] = course["deadline"]
        if any(t.due_at > planner.last_day(source).isoformat() for t in plan.tasks):
            raise HTTPException(409, "PLAN_CHANGED")
    if isinstance(body, Structure):
        # 既有任务可能已经逾期，不能仅因验收时点推移拒绝保留原期限。
        errors = planner.issues(plan, source, people, date.min)
        if errors:
            raise HTTPException(422, "INVALID_COVERAGE")
    check = planner.review(plan, source, number+1, 1)
    if check["verdict"] != "AGREE":
        raise HTTPException(409, "INCOMPLETE_DRAFT")
    return {"request": body.model_dump(), "before": before, "after": after,
            "impact": sorted(impact), "states": states, "team": people, "diff": diff,
            "previous_plan": old.model_dump(), "forecast": {
                "as_of": today.isoformat(), "before": forecast(old, done, people, today),
                "after": forecast(plan, done - impact, people, today)},
            "reuse": sorted(done - impact),
            "hours": sum(t.hours for t in plan.tasks if t.id in impact), "spec": spec.model_dump(),
            "plan": plan.model_dump(), "spec_review": proof, "plan_review": check}


def publish(conn: Connection, pid: int, uid: int, cid: int, proposal: dict) -> None:
    """保留历史任务基线和每个需求版本的映射。"""
    spec = Specification.model_validate(proposal["spec"])
    plan = Plan.model_validate(proposal["plan"])
    version = proposal["request"]["requirement_version"] + 1
    number = proposal["request"]["plan_version"] + 1
    args = {"p": pid, "u": uid, "at": now(), "s": version, "v": number}

    def gate(kind: str, role: str, v: int, draft: dict, proof: dict) -> int:
        values = {**args, "kind": kind, "role": role, "version": v, "key": uuid4().hex,
                  "action": "GENERATE_PLAN" if kind == "PLAN" else "CHANGE_SRS",
                  "result": json.dumps({"draft": draft, "review": proof, "change_id": cid}),
                  "draft": json.dumps(draft), "proof": json.dumps(proof),
                  "hash": bytes.fromhex(planner.fingerprint(proposal)),
                  "roles": freeze("req_analyst", "arch_planner")}
        rid = conn.execute(text("""
            INSERT INTO agent_runs(project_id,actor_id,role_code,action,mode,status,input_revision,
                result,request_key,body_hash,created_at,role_versions)
            SELECT :p,:u,:role,:action,'SAMPLE','SUCCEEDED',COALESCE(MAX(input_revision),0)+1,
                :result,:key,:hash,:at,:roles FROM agent_runs WHERE project_id=:p AND role_code=:role
        """), values).lastrowid
        pin(conn, rid)
        return conn.execute(text("""
            INSERT INTO workflow_gates(project_id,run_id,gate_kind,draft_version,draft,review,
                status,created_at,decided_at,decided_by)
            VALUES (:p,:rid,:kind,:version,:draft,:proof,'ACCEPTED',:at,:at,:u)
        """), {**values, "rid": rid}).lastrowid

    sg = gate("CHANGE_SRS", "req_analyst", version, proposal["spec"], proposal["spec_review"])
    pg = gate("PLAN", "arch_planner", number, proposal["plan"], proposal["plan_review"])
    conn.execute(text("""
        INSERT INTO requirement_versions(project_id,version,gate_id,title,scope,confirmed_by,confirmed_at)
        VALUES (:p,:s,:g,:title,:scope,:u,:at)
    """), {**args, "g": sg, "title": spec.title, "scope": spec.scope})
    conn.execute(text("""
        INSERT INTO requirement_items(project_id,version,item_id,kind,body,related_ids)
        VALUES (:p,:s,:id,:kind,:text,:refs)
    """), [{**args, **i.model_dump(), "refs": json.dumps(i.related_ids)} for i in spec.items])
    conn.execute(text("""
        INSERT INTO plan_versions(project_id,version,requirement_version,gate_id,contract_ref,confirmed_at)
        VALUES (:p,:v,:s,:g,:ref,:at)
    """), {**args, "g": pg, "ref": plan.contract_ref})
    conn.execute(text("""
        INSERT INTO documents(project_id,kind,version,plan_version,markdown,created_at,source_ref,issuer_id)
        VALUES (:p,:kind,:s,:plan,:md,:at,:ref,:u)
    """), [{**args, "kind": kind, "plan": None if kind == "SRS" else number,
            "md": md, "ref": f"change/{cid}"} for kind, md in
           [("SRS", rules.markdown(spec, version)), *documents(plan, number)]])
    prior = {r["task_id"] for r in proposal["states"]}
    for task in plan.tasks:
        values = {**args, **task.model_dump(), "due": datetime.combine(date.fromisoformat(task.due_at),
                                                                         time(23, 59, 59))}
        if task.id in prior:
            conn.execute(text("""
                UPDATE tasks SET plan_version=:v,title=:title,delivery=:delivery,hours=:hours,due_at=:due
                WHERE project_id=:p AND task_id=:id
            """), values)
        else:
            conn.execute(text("""
                INSERT INTO tasks(project_id,task_id,plan_version,title,task_type,delivery,hours,
                                  assignee_id,due_at,baseline)
                VALUES (:p,:id,:v,:title,:type,:delivery,:hours,:assignee_id,:due,:baseline)
            """), {**values, "baseline": task.model_dump_json()})
    # 当前边为投影，历史边保存在各版冻结的计划与验收轮次中。
    conn.execute(text("DELETE FROM task_dependencies WHERE project_id=:p"), args)
    edges = [{**args, "tid": t.id, **edge.model_dump()} for t in plan.tasks for edge in t.dependencies]
    if edges:
        conn.execute(text("""
            INSERT INTO task_dependencies(project_id,task_id,predecessor,kind,contract_ref)
            VALUES (:p,:tid,:task_id,:kind,:contract_ref)
        """), edges)
    conn.execute(text("""
        INSERT INTO task_requirements(project_id,task_id,requirement_version,item_id,check_id,check_text,contribution)
        VALUES (:p,:tid,:s,:item_id,:id,:text,:contribution)
    """), [{**args, **c.model_dump(), "tid": t.id} for t in plan.tasks for c in t.checks])
    for state in proposal["states"]:
        tid = state["task_id"]
        if tid not in proposal["impact"]:
            continue
        status = state["status"]
        params = {**args, "t": tid, "old": state["task_version"],
                  "status": {"DONE": "REJECTED", "PENDING_REVIEW": "IN_PROGRESS"}.get(status, status)}
        if status == "PENDING_REVIEW":
            conn.execute(text("""
                UPDATE submissions SET withdrawn=1 WHERE project_id=:p AND task_id=:t
                    AND COALESCE(reopened_version,task_version)=:old
            """), params)
            event(conn, uid, "SUBMISSION_WITHDRAWN", pid=pid, task_id=tid, change_id=cid)
        if status == "DONE" and tid not in proposal["diff"]["removed"]:
            event(conn, uid, "TASK_REOPENED", pid=pid, task_id=tid, change_id=cid)
        conn.execute(text("""
            UPDATE appeals a JOIN submissions s ON s.id=a.submission_id SET a.status='SUPERSEDED'
            WHERE s.project_id=:p AND s.task_id=:t AND a.status='PENDING'
        """), params)
        if tid in proposal["diff"]["removed"]:
            continue
        conn.execute(text("""
            UPDATE tasks SET task_version=task_version+1,status=:status WHERE project_id=:p AND task_id=:t
        """), params)
    scan(conn, pid, args["at"])
    event(conn, uid, "REQUIREMENT_CHANGED", pid=pid, change_id=cid, version=version,
          plan_version=number, impact=proposal["impact"], reuse=proposal["reuse"],
          added=proposal["diff"]["added"], removed=proposal["diff"]["removed"])


def create_router(engine: Engine) -> APIRouter:
    router = APIRouter(prefix="/api/projects/{pid}/requirement-changes")

    @router.get("")
    def pending(request: Request, pid: int, editing: bool = False):
        with transaction(engine, request) as (conn, user):
            p = leader_project(conn, user, pid)
            development(p)
            if editing:
                version, number, spec, plan = baseline(conn, pid)
                current_tasks(conn, pid, number, plan)
                used = list(conn.scalars(text("""
                    SELECT DISTINCT item_id FROM requirement_items WHERE project_id=:p
                    UNION SELECT task_id FROM tasks WHERE project_id=:p
                """), {"p": pid}))
                next_ids = {k: 1 + max((int(i[1:]) for i in used if i.startswith(k)), default=0)
                            for k in "FNAT"}
                return {"requirement_version": version, "plan_version": number, "items": spec.items,
                        "next_ids": next_ids,
                        "plan": plan, "team": repository.team(conn, p)}
            row = conn.execute(text("SELECT id,proposal FROM requirement_changes WHERE active_slot=:p"),
                               {"p": pid}).mappings().first()
            if row:
                data = json.loads(row.proposal)
                return {"change_id": row.id, **{k: data[k] for k in
                        ("request", "before", "after", "impact", "reuse", "hours",
                         "diff", "previous_plan", "forecast") if k in data}}
            return None

    @router.post("", status_code=201)
    def submit(request: Request, pid: int, body: Change | Structure):
        with transaction(engine, request, write=True) as (conn, user):
            p = leader_project(conn, user, pid, lock=True)
            cmd = Command.of(request, user.id, f"change/{pid}", body.model_dump())
            if result := cmd.replay(conn):
                return result
            development(p)
            if conn.scalar(text("SELECT id FROM requirement_changes WHERE active_slot=:p"), {"p": pid}):
                raise HTTPException(409, "CHANGE_PENDING")
            proposal = propose(conn, p, body)
            cid = conn.execute(text("""
                INSERT INTO requirement_changes(project_id,actor_id,created_at,proposal,status)
                VALUES (:p,:u,:at,:data,'PENDING')
            """), {"p": pid, "u": user.id, "at": now(), "data": json.dumps(proposal)})
            return cmd.save(conn, {"change_id": cid.lastrowid, "status": "PENDING"})

    @router.post("/{cid}/decision")
    def decide(request: Request, pid: int, cid: int, body: Resolution):
        with transaction(engine, request, write=True) as (conn, user):
            p = leader_project(conn, user, pid, lock=True)
            cmd = Command.of(request, user.id, f"resolve/{pid}", [cid, body.model_dump()])
            if result := cmd.replay(conn):
                return result
            development(p)
            row = conn.scalar(text("""
                SELECT proposal FROM requirement_changes WHERE active_slot=:p AND id=:id FOR UPDATE
            """), {"p": pid, "id": cid})
            if not row:
                raise HTTPException(409, "PLAN_CHANGED")
            proposal = json.loads(row)
            status = "CANCELLED"
            if body.decision == "ACCEPT":
                schema = Structure if proposal["request"]["kind"] == "STRUCTURE" else Change
                try:
                    current = propose(conn, p, schema.model_validate(proposal["request"]))
                except HTTPException as exc:
                    if exc.status_code == 422:
                        raise HTTPException(409, "PLAN_CHANGED") from exc
                    raise
                if current != proposal or sorted(body.impact) != proposal["impact"]:
                    raise HTTPException(409, "PLAN_CHANGED")
                publish(conn, pid, user.id, cid, proposal)
                status = "ACCEPTED"
            conn.execute(text("""
                UPDATE requirement_changes SET status=:s,decided_by=:u,decided_at=:at WHERE id=:id
            """), {"s": status, "u": user.id, "at": now(), "id": cid})
            return cmd.save(conn, {"change_id": cid, "status": status})
    return router
