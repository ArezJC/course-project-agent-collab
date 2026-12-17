"""Create synthetic fixtures in an empty, explicitly named demo/test database."""
import os

import sqlalchemy as sa

from .config import Settings
from .main import FIRST_STAGE, now
from .schema_v1 import courses, enrollments, members, projects, users
from .security import password_hash

SAMPLE_USERS = (
    ("demo_admin", "示例管理员", "ADMIN"),
    ("demo_teacher", "示例教师甲", "TEACHER"),
    ("demo_teacher_b", "示例教师乙", "TEACHER"),
    ("demo_leader", "示例学生甲", "STUDENT"),
    ("demo_member", "示例学生乙", "STUDENT"),
    ("demo_outside", "示例学生丙", "STUDENT"),
)


def seed(engine, password: str) -> dict:
    # Explicit environment guard lives in the CLI and the isolated test fixture.
    if not 12 <= len(password) <= 512:
        raise ValueError("DEMO_PASSWORD must contain 12..512 characters")
    with engine.begin() as conn:
        if conn.scalar(sa.select(sa.func.count()).select_from(users)):
            raise RuntimeError("Seed requires an empty database; nothing changed.")
        current = now()
        user_ids = {}
        for username, name, kind in SAMPLE_USERS:
            result = conn.execute(users.insert().values(
                username=username, real_name=name, account_kind=kind,
                password_hash=password_hash(password), is_active=True, skills_json=[],
                weekly_hours=0, created_at=current,
            ))
            user_ids[username] = result.inserted_primary_key[0]
        course_ids = {}
        for code, label, teacher in (
            ("DEMO-A", "需求分析（示例）", "demo_teacher"),
            ("DEMO-B", "软件设计（示例）", "demo_teacher_b"),
        ):
            result = conn.execute(courses.insert().values(
                course_code=code, course_name=label, semester="示例学期",
                teacher_id=user_ids[teacher], timezone="Asia/Shanghai", created_at=current,
            ))
            course_ids[code] = result.inserted_primary_key[0]
        for code, teacher, student, can_create in (
            ("DEMO-A", "demo_teacher", "demo_leader", True),
            ("DEMO-A", "demo_teacher", "demo_member", False),
            ("DEMO-B", "demo_teacher_b", "demo_outside", True),
        ):
            conn.execute(enrollments.insert().values(
                course_id=course_ids[code], user_id=user_ids[student], status="ACTIVE",
                can_create_project=can_create, granted_by=user_ids[teacher],
                created_at=current, updated_at=current,
            ))
        project_ids = {}
        for code, title, leader, member in (
            ("DEMO-A", "实验室设备预约系统", "demo_leader", "demo_member"),
            ("DEMO-A", "教学资料借阅系统", "demo_member", "demo_leader"),
            ("DEMO-B", "课堂互动签到系统", "demo_outside", None),
        ):
            result = conn.execute(projects.insert().values(
                course_id=course_ids[code], title=title, raw_requirement="用于演示的虚构项目。",
                current_stage=FIRST_STAGE, stage_version=1, created_at=current,
            ))
            project_id = result.inserted_primary_key[0]
            project_ids[title] = project_id
            for account, role in ((leader, "LEADER"), (member, "MEMBER")):
                if account:
                    conn.execute(members.insert().values(
                        project_id=project_id, user_id=user_ids[account], project_role=role,
                        is_active=True, joined_at=current,
                    ))
    return {"users": user_ids, "courses": course_ids, "projects": project_ids}


def main() -> None:
    cfg = Settings.from_env()
    if cfg.environment != "local_demo":
        raise RuntimeError("Only APP_ENV=local_demo can seed a demo database.")
    engine = sa.create_engine(cfg.database, hide_parameters=True)
    try:
        seed(engine, os.environ["DEMO_PASSWORD"])
    finally:
        engine.dispose()
    print("Created fictional sample accounts, courses and projects in the demo database.")


if __name__ == "__main__":
    main()
