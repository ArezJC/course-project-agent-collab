"""师生与组织资料管理。动态 SQL 的表和列均由内部枚举确定。"""
import secrets

from fastapi import HTTPException, Request
from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError

from app.common.commands import condition
from app.core.security import password_hash
from app.modules.admin import records
from app.modules.admin.schemas import Access, NewOrg, NewUser, OrgPatch, UserPatch

PARENTS = {"colleges": None, "majors": ("colleges", "college_id"), "classes": ("majors", "major_id")}
COLUMNS = {"users": """id,username,display_name,role,active,credential_ready,can_create_course,
                        college_id,class_id,version""",
           **{k: "id,code,name,active,version" + ("," + v[1] if v else "") for k, v in PARENTS.items()}}
VISIBLE = "demo=0 AND role IN ('TEACHER','STUDENT')"


def view(kind: str, row) -> dict:
    data = dict(row)
    data["resource_etag"] = f'"{kind}-{row.id}-{row.version}"'
    for flag in ("active", "can_create_course", "credential_ready"):
        if flag in data:
            data[flag] = bool(data[flag])
    if kind == "users":
        data["permissions"] = (["MANAGE_OWN_COURSES"] if row.role == "TEACHER" else ["STUDENT"])
        if row.can_create_course:
            data["permissions"].append("CREATE_COURSE")
    return data


def detail(conn: Connection, kind: str, uid: int, lock: bool = False) -> dict:
    sql = f"SELECT {COLUMNS[kind]} FROM {kind} WHERE id=:id"
    if kind == "users":
        sql += " AND " + VISIBLE
    row = conn.execute(text(sql + (" FOR UPDATE" if lock else "")), {"id": uid}).mappings().first()
    if not row:
        raise HTTPException(404, "NOT_FOUND")
    return view(kind, row)


def listing(conn: Connection, kind: str, cursor: int, limit: int, **filters) -> dict:
    sql = f"SELECT {COLUMNS[kind]} FROM {kind} WHERE id>:cursor"
    if kind == "users":
        sql += " AND " + VISIBLE
    for key, value in filters.items():
        if value is None:
            continue
        if key not in COLUMNS[kind].replace(" ", "").replace("\n", "").split(","):
            raise HTTPException(422, "INVALID_INPUT")
        if key in ("username", "display_name", "name"):
            sql += f" AND LOCATE(:{key},{key})>0"
        else:
            sql += f" AND {key}=:{key}"
    rows = conn.execute(text(sql + " ORDER BY id LIMIT :n"),
                        {**filters, "cursor": cursor, "n": limit+1}).mappings()
    return records.page((view(kind, row) for row in rows), limit)


def lock_chain(conn: Connection, kind: str, uid: int) -> None:
    """父引用不可改。先读路径，再从根起锁定并复验启用状态。"""
    if parent := PARENTS[kind]:
        pid = conn.scalar(text(f"SELECT {parent[1]} FROM {kind} WHERE id=:id"), {"id": uid})
        if pid is None:
            raise HTTPException(409, "ORG_INACTIVE")
        lock_chain(conn, parent[0], pid)
    if not conn.scalar(text(f"SELECT active FROM {kind} WHERE id=:id FOR UPDATE"), {"id": uid}):
        raise HTTPException(409, "ORG_INACTIVE")


def affiliation(conn: Connection, data: dict) -> None:
    if data.get("college_id"):
        lock_chain(conn, "colleges", data["college_id"])
    if data.get("class_id"):
        lock_chain(conn, "classes", data["class_id"])


def create(conn: Connection, request: Request, kind: str, body: NewUser | NewOrg) -> dict:
    data = body.model_dump(exclude_none=True)
    if old := records.replay(conn, request, data):
        return detail(conn, kind, int(old.target_id))
    if isinstance(body, NewUser):
        affiliation(conn, data)
        data.update(password_hash=password_hash(secrets.token_urlsafe(48)), active=False,
                    credential_ready=False, can_create_course=False)
    else:
        parent = PARENTS[kind]
        if data.keys() - {"name", "code"} != ({parent[1]} if parent else set()):
            raise HTTPException(422, "INVALID_INPUT")
        if parent:
            lock_chain(conn, parent[0], data[parent[1]])
    keys = ",".join(data)
    values = ",".join(":" + key for key in data)
    try:
        uid = conn.execute(text(f"INSERT INTO {kind} ({keys}) VALUES ({values})"), data).lastrowid
    except IntegrityError as exc:
        if exc.orig.args[0] == 1062:
            raise HTTPException(409, "DUPLICATE") from None
        raise
    records.succeeded(conn, request, uid, 1)
    return detail(conn, kind, uid)


def update_user(conn: Connection, request: Request, uid: int, body: Access | UserPatch) -> dict:
    detail(conn, "users", uid)
    data = body.model_dump(exclude_unset=True, exclude={"reason"})
    affiliation(conn, data)
    old = detail(conn, "users", uid, True)
    request.state.before = old["version"]
    condition(request, old["resource_etag"])
    if isinstance(body, Access):
        if body.role != old["role"] and conn.scalar(text("""
            SELECT EXISTS(SELECT 1 FROM courses WHERE teacher_id=:id AND active)
                OR EXISTS(SELECT 1 FROM course_enrollments WHERE user_id=:id AND active)
                OR EXISTS(SELECT 1 FROM project_members WHERE user_id=:id AND active)
        """), {"id": uid}):
            raise HTTPException(409, "ROLE_IN_USE")
        data.update(college_id=body.college_id, class_id=body.class_id)
    elif ("college_id" in data and old["role"] != "TEACHER"
          or "class_id" in data and old["role"] != "STUDENT"):
        raise HTTPException(422, "INVALID_INPUT")
    if data.get("active") and not old["credential_ready"]:
        raise HTTPException(409, "CREDENTIAL_REQUIRED")
    revoke = any(k in data and data[k] != old[k] for k in ("role", "active", "can_create_course"))
    fields = ",".join(f"{key}=:{key}" for key in data)
    conn.execute(text(f"""
        UPDATE users SET {fields},version=version+1,auth_version=auth_version+:bump WHERE id=:id
    """), {**data, "id": uid, "bump": int(revoke)})
    if revoke:
        conn.execute(text("DELETE FROM browser_sessions WHERE user_id=:id"), {"id": uid})
    records.succeeded(conn, request, uid, old["version"]+1)
    return detail(conn, "users", uid)


REFERENCES = {
    "colleges": """EXISTS(SELECT 1 FROM majors WHERE college_id=:id AND active)
                    OR EXISTS(SELECT 1 FROM users WHERE college_id=:id)""",
    "majors": "EXISTS(SELECT 1 FROM classes WHERE major_id=:id AND active)",
    "classes": "EXISTS(SELECT 1 FROM users WHERE class_id=:id)",
}


def update_org(conn: Connection, request: Request, kind: str, uid: int, body: OrgPatch) -> dict:
    ref = detail(conn, kind, uid)
    if body.active and (parent := PARENTS[kind]):
        lock_chain(conn, parent[0], ref[parent[1]])
    old = detail(conn, kind, uid, True)
    request.state.before = old["version"]
    condition(request, old["resource_etag"])
    if body.active is False and conn.scalar(text("SELECT " + REFERENCES[kind]), {"id": uid}):
        raise HTTPException(409, "ORG_IN_USE")
    conn.execute(text(f"""
        UPDATE {kind} SET name=COALESCE(:name,name),active=COALESCE(:active,active),
            version=version+1 WHERE id=:id
    """), {**body.model_dump(), "id": uid})
    records.succeeded(conn, request, uid, old["version"]+1)
    return detail(conn, kind, uid)
