"""Frozen initial DEV-010 schema; later revisions should not edit this file."""
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

metadata = sa.MetaData()
options = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4",
           "mysql_collate": "utf8mb4_0900_ai_ci"}


def pk() -> sa.Column:
    return sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True)


def stamp(name: str) -> sa.Column:
    return sa.Column(name, mysql.DATETIME(fsp=6), nullable=False)


users = sa.Table(
    "users", metadata, pk(),
    sa.Column("username", sa.String(96), unique=True, nullable=False),
    sa.Column("real_name", sa.String(120), nullable=False),
    sa.Column("account_kind", sa.Enum("ADMIN", "TEACHER", "STUDENT"), nullable=False),
    sa.Column("password_hash", sa.String(160), nullable=False),
    sa.Column("is_active", sa.Boolean, nullable=False),
    sa.Column("skills_json", sa.JSON, nullable=False),
    sa.Column("weekly_hours", sa.Integer, nullable=False),
    stamp("created_at"), **options,
)
courses = sa.Table(
    "courses", metadata, pk(),
    sa.Column("course_code", sa.String(48), nullable=False),
    sa.Column("course_name", sa.String(160), nullable=False),
    sa.Column("semester", sa.String(40), nullable=False),
    sa.Column("teacher_id", sa.ForeignKey("users.id"), nullable=False),
    sa.Column("timezone", sa.String(64), nullable=False),
    stamp("created_at"),
    sa.UniqueConstraint("course_code", "semester", name="uq_course_semester"),
    **options,
)
enrollments = sa.Table(
    "course_enrollments", metadata,
    sa.Column("course_id", sa.ForeignKey("courses.id"), primary_key=True),
    sa.Column("user_id", sa.ForeignKey("users.id"), primary_key=True),
    sa.Column("status", sa.Enum("ACTIVE", "INACTIVE"), nullable=False),
    sa.Column("can_create_project", sa.Boolean, nullable=False),
    sa.Column("granted_by", sa.ForeignKey("users.id"), nullable=False),
    stamp("created_at"), stamp("updated_at"),
    sa.Index("ix_enrollment_user", "user_id", "status"), **options,
)
projects = sa.Table(
    "projects", metadata, pk(),
    sa.Column("course_id", sa.ForeignKey("courses.id"), nullable=False),
    sa.Column("title", sa.String(160), nullable=False),
    sa.Column("raw_requirement", sa.Text, nullable=False),
    sa.Column("current_stage", sa.String(32), nullable=False),
    sa.Column("stage_version", sa.Integer, nullable=False),
    sa.Column("srs_locked_at", mysql.DATETIME(fsp=6)),
    stamp("created_at"),
    sa.Index("ix_project_course_stage", "course_id", "current_stage"), **options,
)
members = sa.Table(
    "project_members", metadata, pk(),
    sa.Column("project_id", sa.ForeignKey("projects.id"), nullable=False),
    sa.Column("user_id", sa.ForeignKey("users.id"), nullable=False),
    sa.Column("project_role", sa.Enum("LEADER", "MEMBER"), nullable=False),
    sa.Column("is_active", sa.Boolean, nullable=False),
    sa.Column("active_leader_slot", sa.Integer, sa.Computed(
        "CASE WHEN is_active = 1 AND project_role = 'LEADER' THEN 1 ELSE NULL END",
        persisted=True,
    )),
    stamp("joined_at"),
    sa.UniqueConstraint("project_id", "user_id", name="uq_project_member"),
    sa.UniqueConstraint("project_id", "active_leader_slot", name="uq_active_project_leader"),
    sa.Index("ix_member_user_active", "user_id", "is_active"), **options,
)
events = sa.Table(
    "collaboration_logs", metadata, pk(),
    sa.Column("scope", sa.Enum("PROJECT"), nullable=False),
    sa.Column("course_id", sa.ForeignKey("courses.id"), nullable=False),
    sa.Column("project_id", sa.ForeignKey("projects.id"), nullable=False),
    sa.Column("actor_type", sa.Enum("HUMAN"), nullable=False),
    sa.Column("actor_user_id", sa.ForeignKey("users.id"), nullable=False),
    sa.Column("actor_label", sa.String(120), nullable=False),
    sa.Column("action_type", sa.String(64), nullable=False),
    sa.Column("stage", sa.String(32), nullable=False),
    sa.Column("event_key", sa.String(64), nullable=False, unique=True),
    sa.Column("summary", sa.String(200), nullable=False),
    sa.Column("payload_json", sa.JSON, nullable=False),
    stamp("created_at"),
    sa.Index("ix_event_project_created", "project_id", "created_at", "id"), **options,
)
receipts = sa.Table(
    "command_receipts", metadata,
    sa.Column("actor_user_id", sa.ForeignKey("users.id"), primary_key=True),
    sa.Column("action", sa.String(40), primary_key=True),
    sa.Column("target_scope", sa.String(60), primary_key=True),
    sa.Column("idempotency_key", sa.String(64), primary_key=True),
    sa.Column("request_hash", sa.String(64), nullable=False),
    sa.Column("response_json", sa.JSON, nullable=False),
    stamp("created_at"), **options,
)
sessions = sa.Table(
    "browser_sessions", metadata,
    sa.Column("token_hash", sa.String(64), primary_key=True),
    sa.Column("user_id", sa.ForeignKey("users.id"), nullable=False),
    stamp("expires_at"), stamp("created_at"),
    sa.Index("ix_session_expiry", "expires_at"), **options,
)
