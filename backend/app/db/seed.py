"""仅向空的本地演示库写入虚构课程。"""
import os
import secrets

from sqlalchemy import Engine, inspect, text

from app.core.security import password_hash
from app.core.config import Settings
from app.db.engine import database
from app.modules.projects.repository import insert_project
from app.modules.projects.schemas import ProjectInput


def seed(engine: Engine, *, compose: bool = False) -> None:
    if not Settings.load().demo or engine.url.host != ("db" if compose else "127.0.0.1"):
        raise ValueError("仅支持本机演示库")
    password = os.getenv("DEMO_PASSWORD") or secrets.token_urlsafe(32)
    with engine.begin() as conn:
        if conn.scalar(text("SELECT COUNT(*) FROM users")):
            raise ValueError("需要空演示库")
        for uid, username, name, role in (
            (1, "leader", "林夏", "STUDENT"), (2, "member", "陈宇", "STUDENT"),
            (3, "peer", "苏晴", "STUDENT"), (4, "teacher", "赵老师", "TEACHER"),
            (5, "admin", "周宁", "ADMIN"), (6, "other", "沈老师", "TEACHER"),
            (7, "former", "方可", "STUDENT"),
        ):
            conn.execute(text("""
                INSERT INTO users (id,username,display_name,password_hash,role,demo)
                VALUES (:uid,:username,:name,:password,:role,1)
            """), {"uid": uid, "username": username, "name": name,
                   "password": password_hash(password), "role": role})
        conn.execute(text("""
            INSERT INTO courses (id,name,term,teacher_id) VALUES
            (1,'软件工程课程设计','2026 秋季',4),(2,'数据库原理','2026 春季',6)
        """))
        conn.execute(text("""
            INSERT INTO course_enrollments (course_id,user_id,active,can_create) VALUES
            (1,1,1,1),(1,2,1,0),(1,3,1,1),(1,7,0,1),(2,1,1,0),(2,3,1,1)
        """))
        # 升级演练还会在旧版结构上播种。
        if any(c["name"] == "can_create_course" for c in inspect(conn).get_columns("users")):
            conn.execute(text("UPDATE users SET can_create_course=1 WHERE demo=1 AND role='TEACHER'"))
        p1 = insert_project(conn, ProjectInput(course_id=1, title="实验室设备预约系统",
                            initial_requirement="学生选择设备和时段提交预约。多人同时预约时，只允许一人成功。"), 1)
        p2 = insert_project(conn, ProjectInput(course_id=1, title="图书借阅管理系统"), 3)
        insert_project(conn, ProjectInput(course_id=1, title="校园失物招领平台"), 3)
        insert_project(conn, ProjectInput(course_id=2, title="数据建模实验报告"), 3)
        conn.execute(text("""
            INSERT INTO project_members (project_id,user_id,role,active)
            VALUES (:p1,2,'MEMBER',1),(:p1,7,'MEMBER',0),(:p2,1,'MEMBER',1)
        """), {"p1": p1, "p2": p2})


if __name__ == "__main__":
    seed(database())
