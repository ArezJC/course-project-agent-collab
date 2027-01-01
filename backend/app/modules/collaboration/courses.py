"""课程、选课资格和画像。本人画像同步到所有活动项目的规划输入。"""
import json

from fastapi import APIRouter, HTTPException, Request, Response
from sqlalchemy import Connection, Engine, RowMapping, text

from app.common.commands import Command, condition, event
from app.modules.auth.service import transaction
from app.modules.collaboration import members
from app.modules.collaboration.schemas import Course, Enrollment, Policy, Profile


def teacher(conn: Connection, user: RowMapping, cid: int, write: bool = False) -> RowMapping:
    if user.role != "TEACHER":
        raise HTTPException(403, "TEACHER_REQUIRED")
    row = conn.execute(text("""
        SELECT id,policy,policy_version FROM courses WHERE teacher_id=:u AND active=1 AND id=:c
    """ + (" FOR UPDATE" if write else " FOR SHARE")), {"u": user.id, "c": cid}).mappings().first()
    if not row:
        raise HTTPException(404, "NOT_FOUND")
    return row


def policy_view(row: RowMapping) -> dict:
    return {"mode": row.policy, "resource_etag": f'"policy-{row.id}-{row.policy_version}"'}


def enrollment(row: RowMapping) -> dict:
    return {"user_id": row.user_id, "display_name": row.display_name,
            "active": bool(row.active), "can_create": bool(row.can_create),
            "resource_etag": f'"enrollment-{row.course_id}-{row.user_id}-{row.version}"'}


def enroll(conn: Connection, request: Request, actor: int, cid: int, uid: int,
           body: Enrollment) -> None:
    args = {"u": uid, "c": cid, "demo": request.app.state.settings.demo}
    if not conn.scalar(text("""
        SELECT id FROM users WHERE role='STUDENT' AND active=1 AND demo=:demo AND id=:u FOR UPDATE
    """), args):
        raise HTTPException(404, "NOT_FOUND")
    ver = conn.scalar(text("""
        SELECT version FROM course_enrollments WHERE course_id=:c AND user_id=:u FOR UPDATE
    """), args)
    condition(request, f'"enrollment-{cid}-{uid}-{ver}"' if ver else None)
    if not body.active and (body.can_create or not ver):
        raise HTTPException(422, "INVALID_INPUT")
    conn.execute(text("""
        INSERT INTO course_enrollments(course_id,user_id,active,can_create)
        VALUES (:c,:u,:active,:can_create)
        ON DUPLICATE KEY UPDATE active=:active,can_create=:can_create,version=version+1
    """), {**args, **body.model_dump()})
    if not body.active:
        projects = conn.scalars(text("""
            SELECT p.id FROM projects p JOIN project_members m ON m.project_id=p.id
            WHERE p.course_id=:c AND m.user_id=:u AND m.active=1 ORDER BY p.id FOR UPDATE
        """), args).all()
        for pid in projects:
            members.remove(conn, pid, uid, actor)
    event(conn, actor, "ENROLLMENT_CHANGED", cid=cid, user_id=uid,
          version=(ver or 0) + 1, **body.model_dump())


def profile(conn: Connection, user: RowMapping) -> dict:
    if user.role != "STUDENT":
        raise HTTPException(403, "STUDENT_REQUIRED")
    row = conn.execute(text("""
        SELECT skills,weekly_hours,profile_version FROM users WHERE id=:u FOR SHARE
    """), {"u": user.id}).mappings().one()
    return {"skills": json.loads(row.skills or "[]"), "weekly_hours": row.weekly_hours,
            "resource_etag": f'"profile-{user.id}-{row.profile_version}"'}


def create_router(engine: Engine) -> APIRouter:
    router = APIRouter(prefix="/api")

    @router.post("/courses", status_code=201)
    def create(request: Request, body: Course):
        with transaction(engine, request, write=True) as (conn, user):
            if user.role != "TEACHER":
                raise HTTPException(403, "TEACHER_REQUIRED")
            if not user.can_create_course:
                raise HTTPException(403, "COURSE_CREATION_DENIED")
            cmd = Command.of(request, user.id, "create-course", body.model_dump())
            if result := cmd.replay(conn):
                return result
            cid = conn.execute(text("""
                INSERT INTO courses(name,term,teacher_id) VALUES (:name,:term,:u)
            """), {**body.model_dump(), "u": user.id}).lastrowid
            event(conn, user.id, "COURSE_CREATED", cid=cid)
            return cmd.save(conn, {"id": cid})

    @router.get("/courses/{cid}/policy")
    def policy(cid: int, request: Request, response: Response):
        with transaction(engine, request) as (conn, user):
            data = policy_view(teacher(conn, user, cid))
            response.headers["ETag"] = data["resource_etag"]
            return data

    @router.put("/courses/{cid}/policy", status_code=204)
    def set_policy(cid: int, request: Request, body: Policy):
        with transaction(engine, request, write=True) as (conn, user):
            row = teacher(conn, user, cid, True)
            condition(request, policy_view(row)["resource_etag"])
            conn.execute(text("""
                UPDATE courses SET policy=:mode,policy_version=policy_version+1 WHERE id=:c
            """), {"mode": body.mode, "c": cid})
            event(conn, user.id, "POLICY_CHANGED", cid=cid, previous=row.policy,
                  mode=body.mode, version=row.policy_version + 1)

    @router.get("/courses/{cid}/enrollments")
    def roster(cid: int, request: Request):
        with transaction(engine, request) as (conn, user):
            teacher(conn, user, cid)
            return [enrollment(r) for r in conn.execute(text("""
                SELECT e.*,u.display_name FROM course_enrollments e JOIN users u ON u.id=e.user_id
                WHERE e.course_id=:c AND u.demo=:demo ORDER BY e.user_id
            """), {"c": cid, "demo": request.app.state.settings.demo}).mappings()]

    @router.get("/courses/{cid}/enrollments/{uid}")
    def qualification(cid: int, uid: int, request: Request, response: Response):
        with transaction(engine, request) as (conn, user):
            teacher(conn, user, cid)
            row = conn.execute(text("""
                SELECT e.*,u.display_name FROM course_enrollments e JOIN users u ON u.id=e.user_id
                WHERE e.course_id=:c AND e.user_id=:u AND u.demo=:demo
            """), {"c": cid, "u": uid, "demo": request.app.state.settings.demo}).mappings().first()
            if not row:
                raise HTTPException(404, "NOT_FOUND")
            data = enrollment(row)
            response.headers["ETag"] = data["resource_etag"]
            return data

    @router.put("/courses/{cid}/enrollments/{uid}", status_code=204)
    def qualify(cid: int, uid: int, request: Request, body: Enrollment):
        with transaction(engine, request, write=True) as (conn, user):
            teacher(conn, user, cid, True)
            enroll(conn, request, user.id, cid, uid, body)

    @router.get("/me/profile")
    def get_profile(request: Request, response: Response):
        with transaction(engine, request) as (conn, user):
            data = profile(conn, user)
            response.headers["ETag"] = data["resource_etag"]
            return data

    @router.put("/me/profile", status_code=204)
    def update_profile(request: Request, body: Profile):
        with transaction(engine, request, write=True) as (conn, user):
            condition(request, profile(conn, user)["resource_etag"])
            params = {"s": json.dumps(body.skills), "h": body.weekly_hours, "u": user.id}
            conn.execute(text("""
                UPDATE users SET skills=:s,weekly_hours=:h,profile_version=profile_version+1 WHERE id=:u
            """), params)
            conn.execute(text("""
                UPDATE project_members m JOIN projects p ON p.id=m.project_id
                SET m.skills=:s,m.weekly_hours=:h,m.version=m.version+1
                WHERE m.user_id=:u AND m.active=1 AND p.stage<>'ARCHIVED'
            """), params)
            event(conn, user.id, "PROFILE_UPDATED")

    return router
