"""验证真实 Alembic 入口生成 SQL 前的环境隔离，不连接数据库。"""
from io import StringIO
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config


def migration_sql(monkeypatch, mode, database):
    monkeypatch.setenv("APP_ENV", mode)
    monkeypatch.setenv("DATABASE_URL", f"mysql+pymysql://127.0.0.1/{database}")
    output = StringIO()
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"), output_buffer=output)
    command.upgrade(config, "head", sql=True)
    return output.getvalue()


@pytest.mark.parametrize(("mode", "database", "reason"), [
    ("local_demo", "course_test", "local_demo requires"),
    ("test", "course_demo", "test requires"),
    ("test", "course", "test requires"),
    ("production", "course_TEST", "production cannot use"),
    ("invalid", "course", "unsupported APP_ENV"),
    ("test", "course_test?db=course", "only in the path"),
    ("local_demo", "course_demo?database=course", "only in the path"),
])
def test_migration_rejects_mismatched_database(monkeypatch, mode, database, reason):
    with pytest.raises(ValueError, match=reason):
        migration_sql(monkeypatch, mode, database)


@pytest.mark.parametrize("mode", ["test", "local_demo"])
def test_migration_accepts_isolated_database(monkeypatch, mode):
    database = "course_test" if mode == "test" else "course_demo"
    sql = migration_sql(monkeypatch, mode, database + "?charset=utf8mb4")
    assert "CREATE TABLE browser_sessions" in sql
    assert "CREATE TABLE projects" in sql
    assert "0001_dev010" in sql
