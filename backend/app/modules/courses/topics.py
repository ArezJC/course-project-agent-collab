"""课程选题。写入以课程行串行化，来源、决定和组长关系共用事务。"""
import json
from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request
from pydantic import AwareDatetime, Field, StringConstraints, field_validator, model_validator
from sqlalchemy import Connection, Engine, RowMapping, text

from app.common.clock import now
from app.common.commands import Command, condition, event
from app.common.schemas import StrictModel
from app.modules.auth.service import transaction
from app.modules.courses.repository import COURSE_ACCESS, scope
from app.modules.projects import repository as projects
from app.modules.projects.schemas import ProjectInput

Criterion = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]


class TopicInput(StrictModel):
    title: str = Field(min_length=1, max_length=160)
    requirements: str = Field(min_length=1, max_length=12000)
    deadline: AwareDatetime
    criteria: list[Criterion] = Field(min_length=1, max_length=32)
    source_id: str | None = Field(None, pattern=r"^[a-f0-9]{32}$")

    @field_validator("deadline", mode="before")
    @classmethod
    def parse_deadline(cls, value: str) -> datetime:
        if not isinstance(value, str):
            raise ValueError("须使用带时区的时间")
        parsed = datetime.fromisoformat(value)
        if not parsed.tzinfo:
            raise ValueError("缺少时区")
        try:
            return parsed.astimezone(UTC)
        except OverflowError as exc:
            raise ValueError("时间超出范围") from exc


class Claim(StrictModel):
    version: int = Field(gt=0, le=2**32-1)


class TopicDecision(Claim):
    decision: Literal["APPROVE", "RETURN"]
    feedback: str | None = Field(None, min_length=1, max_length=1000)

    @model_validator(mode="after")
    def validate_feedback(self) -> "TopicDecision":
        if self.decision == "RETURN" and not self.feedback:
            raise ValueError("退回须说明理由")
        return self


def access(conn: Connection, user: RowMapping, cid: int, role: str | None = None) -> None:
    row = conn.execute(text("SELECT e.can_create " + COURSE_ACCESS + " AND c.id=:c"
                            + (" FOR UPDATE" if role else " FOR SHARE")),
                       {**scope(user), "c": cid}).mappings().first()
    if not row:
        raise HTTPException(404, "NOT_FOUND")
    if role and (user.role != role or (role == "STUDENT" and not row.can_create)):
        raise HTTPException(403, "CREATE_FORBIDDEN")


def eligible(conn: Connection, cid: int, uid: int, demo: bool) -> None:
    if not conn.scalar(text("""
        SELECT e.can_create FROM course_enrollments e JOIN users u ON u.id=e.user_id
        WHERE e.course_id=:c AND e.user_id=:u AND e.active AND u.active
          AND u.role='STUDENT' AND u.demo=:demo FOR SHARE
    """), {"c": cid, "u": uid, "demo": demo}):
        raise HTTPException(403, "CREATE_FORBIDDEN")


def available(conn: Connection, cid: int, uid: int) -> None:
    if conn.scalar(text("SELECT 1 FROM topic_proposals WHERE course_id=:c AND pending=:u FOR UPDATE"),
                   {"c": cid, "u": uid}):
        raise HTTPException(409, "PROPOSAL_PENDING")


def tag(row: RowMapping, proposal: bool) -> str:
    kind = "proposal" if proposal else "topic"
    return f'"{kind}-{row.course_id}-{row.id}-{row.version}"'


def snapshot(row: RowMapping) -> dict:
    return {"title": row.title, "requirements": row.requirements,
            "deadline": row.deadline.replace(tzinfo=UTC).isoformat(),
            "criteria": json.loads(row.criteria)}


def records(conn: Connection, user: RowMapping, cid: int, proposal: bool) -> list[dict]:
    access(conn, user, cid)
    args = {"c": cid, "u": user.id, "teacher": user.role == "TEACHER", "now": now()}
    if proposal:
        sql = """
            SELECT r.*,o.project_id FROM topic_proposals r LEFT JOIN project_origins o
              ON o.course_id=r.course_id AND o.proposal_id=r.id AND o.version=r.version
            WHERE r.course_id=:c AND (:teacher OR r.author_id=:u)
        """
    else:
        sql = """
            SELECT r.* FROM course_topics r WHERE r.course_id=:c AND NOT EXISTS (
                SELECT 1 FROM course_topics v WHERE v.course_id=:c AND v.id=r.id AND v.version>r.version
            ) AND (:teacher OR (r.deadline>:now AND NOT EXISTS (
                SELECT 1 FROM project_origins o WHERE o.course_id=:c AND o.topic_id=r.id AND o.leader_id=:u
            )))
        """
    result = []
    for row in conn.execute(text(sql + " ORDER BY r.created_at DESC,r.version DESC"), args).mappings():
        item = {**snapshot(row), "id": row.id, "version": row.version,
                "resource_etag": tag(row, proposal), "created_at": row.created_at.replace(tzinfo=UTC)}
        if proposal:
            item.update(status=row.status, author_id=row.author_id, feedback=row.feedback,
                        project_id=row.project_id, reviewer=row.reviewer,
                        decided_at=row.decided_at.replace(tzinfo=UTC) if row.decided_at else None)
        result.append(item)
    return result


def current(conn: Connection, cid: int, sid: str, proposal: bool, uid: int | None = None) -> RowMapping:
    table = "topic_proposals" if proposal else "course_topics"
    row = conn.execute(text(f"""
        SELECT * FROM {table} WHERE course_id=:c AND id=:s AND (:u IS NULL OR author_id=:u)
        ORDER BY version DESC LIMIT 1 FOR UPDATE
    """), {"c": cid, "s": sid, "u": uid}).mappings().first()
    if not row:
        raise HTTPException(404, "NOT_FOUND")
    return row


def command(request: Request, uid: int, cid: int, action: str, body: StrictModel,
            sid: str | None = None) -> Command:
    return Command.of(request, uid, f"{action}:{cid}", [
        sid, request.headers.getlist("if-match"), request.headers.getlist("if-none-match"),
        body.model_dump(mode="json"),
    ])


def submit(engine: Engine, request: Request, cid: int, body: TopicInput, proposal: bool) -> dict:
    table = "topic_proposals" if proposal else "course_topics"
    action = "PROPOSAL_SUBMITTED" if proposal else "TOPIC_PUBLISHED"
    started = now()
    with transaction(engine, request, write=True) as (conn, user):
        access(conn, user, cid, "STUDENT" if proposal else "TEACHER")
        cmd = command(request, user.id, cid, action, body)
        if result := cmd.replay(conn):
            return result
        if proposal:
            available(conn, cid, user.id)
            # 如果本次提交等待锁期间另一会话已领取成功，要求刷新后重新选择。
            if conn.scalar(text("""
                SELECT 1 FROM team_events WHERE course_id=:c AND actor_id=:u
                  AND action='TOPIC_CLAIMED' AND created_at>=:start LIMIT 1
            """), {"c": cid, "u": user.id, "start": started}):
                raise HTTPException(409, "VERSION_CONFLICT")
        sid, version = body.source_id or uuid4().hex, 1
        if body.source_id:
            prior = current(conn, cid, sid, proposal, user.id if proposal else None)
            condition(request, tag(prior, proposal))
            if proposal and prior.status != "RETURNED":
                raise HTTPException(409, "VERSION_CONFLICT")
            version = prior.version + 1
        elif "if-match" in request.headers or "if-none-match" in request.headers:
            condition(request, None)
        deadline = body.deadline.replace(tzinfo=None)
        if deadline <= now():
            raise HTTPException(422, "DEADLINE")
        criteria = [{"id": f"C{i}", "text": value} for i, value in enumerate(body.criteria, 1)]
        conn.execute(text(f"""
            INSERT INTO {table}(course_id,id,version,title,requirements,deadline,criteria,author_id,created_at)
            VALUES (:c,:s,:v,:title,:requirements,:deadline,:criteria,:u,:t)
        """), {"c": cid, "s": sid, "v": version, "title": body.title, "requirements": body.requirements,
               "deadline": deadline, "criteria": json.dumps(criteria), "u": user.id, "t": now()})
        event(conn, user.id, action, cid=cid, source_id=sid, version=version)
        return cmd.save(conn, {"id": sid, "version": version,
                               "resource_etag": tag(current(conn, cid, sid, proposal), proposal)})


def establish(conn: Connection, row: RowMapping, uid: int, proposal: bool) -> int:
    if not proposal and conn.scalar(text("""
        SELECT 1 FROM project_origins WHERE course_id=:c AND topic_id=:s AND leader_id=:u FOR UPDATE
    """), {"c": row.course_id, "s": row.id, "u": uid}):
        raise HTTPException(409, "ALREADY_CLAIMED")
    project = ProjectInput(course_id=row.course_id, title=row.title, initial_requirement=row.requirements)
    pid = projects.insert_project(conn, project, uid)
    conn.execute(text("""
        INSERT INTO project_origins(project_id,course_id,leader_id,topic_id,proposal_id,version,snapshot)
        VALUES (:p,:c,:u,:topic,:proposal,:v,:snapshot)
    """), {"p": pid, "c": row.course_id, "u": uid, "topic": None if proposal else row.id,
           "proposal": row.id if proposal else None, "v": row.version, "snapshot": json.dumps(snapshot(row))})
    return pid


def resolve(engine: Engine, request: Request, cid: int, sid: str, body: Claim) -> dict:
    proposal = isinstance(body, TopicDecision)
    with transaction(engine, request, write=True) as (conn, user):
        access(conn, user, cid, "TEACHER" if proposal else "STUDENT")
        cmd = command(request, user.id, cid, "decision" if proposal else "claim", body, sid)
        row = current(conn, cid, sid, proposal)
        uid = row.author_id if proposal else user.id
        if proposal:
            eligible(conn, cid, uid, request.app.state.settings.demo)
        if result := cmd.replay(conn):
            if result["project_id"]:
                projects.project(conn, user, result["project_id"])
            return result
        condition(request, tag(row, proposal))
        if body.version != row.version or (proposal and row.status != "PENDING"):
            raise HTTPException(409, "VERSION_CONFLICT")
        if not proposal:
            available(conn, cid, uid)
        returned = isinstance(body, TopicDecision) and body.decision == "RETURN"
        if not returned and row.deadline <= now():
            raise HTTPException(409, "DEADLINE")
        status = "RETURNED" if returned else "APPROVED" if proposal else "CLAIMED"
        if isinstance(body, TopicDecision):
            conn.execute(text("""
                UPDATE topic_proposals SET status=:status,reviewer=:u,feedback=:feedback,decided_at=:t
                WHERE course_id=:c AND id=:s AND version=:v AND status='PENDING'
            """), {"status": status, "u": user.id, "feedback": body.feedback, "t": now(),
                   "c": cid, "s": sid, "v": row.version})
        pid = None if returned else establish(conn, row, uid, proposal)
        event(conn, user.id, "PROPOSAL_"+status if proposal else "TOPIC_CLAIMED",
              cid=cid, pid=pid, source_id=sid, version=row.version, applicant=uid)
        return cmd.save(conn, {"project_id": pid, "status": status, "leader_id": uid if pid else None})


def create_router(engine: Engine) -> APIRouter:
    router = APIRouter(prefix="/api/courses/{cid}")

    @router.get("/topics")
    def topics(cid: int, request: Request):
        with transaction(engine, request) as (conn, user):
            return records(conn, user, cid, False)

    @router.get("/proposals")
    def proposals(cid: int, request: Request):
        with transaction(engine, request) as (conn, user):
            return records(conn, user, cid, True)

    @router.post("/topics", status_code=201)
    def publish(cid: int, request: Request, body: TopicInput):
        return submit(engine, request, cid, body, False)

    @router.post("/proposals", status_code=201)
    def propose(cid: int, request: Request, body: TopicInput):
        return submit(engine, request, cid, body, True)

    @router.post("/topics/{sid}/claim", status_code=201)
    def claim(cid: int, sid: str, request: Request, body: Claim):
        return resolve(engine, request, cid, sid, body)

    @router.post("/proposals/{sid}/decision")
    def decide(cid: int, sid: str, request: Request, body: TopicDecision):
        return resolve(engine, request, cid, sid, body)

    return router
