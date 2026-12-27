from sqlalchemy import text


def scope(user) -> dict:
    return {"uid": user["id"], "role": user["role"]}


COURSE_ACCESS = """
    FROM courses c
    LEFT JOIN course_enrollments e ON e.course_id=c.id AND e.user_id=:uid AND e.active=1
    WHERE c.active=1 AND ((:role='TEACHER' AND c.teacher_id=:uid)
        OR (:role='STUDENT' AND e.user_id IS NOT NULL))
"""


def courses(conn, user) -> list[dict]:
    rows = conn.execute(text("""
        SELECT c.id,c.name,c.term,COALESCE(e.can_create,0) AS can_create
    """ + COURSE_ACCESS + " ORDER BY c.id"), scope(user)).mappings()
    return [{**row, "can_create": user["role"] == "STUDENT" and bool(row["can_create"])}
            for row in rows]
