"""部署方在本地终端预置首个管理员或初始化指定师生，禁止从参数读取口令。"""
import argparse
import getpass
import sys
from uuid import uuid4

from sqlalchemy import Engine, text

from app.common.schemas import StrictModel
from app.core.config import Settings
from app.core.security import password_hash
from app.db.engine import database
from app.modules.admin.records import audit
from app.modules.admin.schemas import LoginName, Name


class Bootstrap(StrictModel):
    username: LoginName
    display_name: Name


def initialize(engine: Engine, username: str, password: str, *, bootstrap: str | None = None) -> None:
    """仅允许一次初始化。普通账号须另由管理员显式启用。"""
    if not 12 <= len(password) <= 256 or not password.strip():
        raise ValueError("口令长度须为 12 至 256 个字符")
    digest = password_hash(password)
    with engine.begin() as conn:
        if bootstrap is not None:
            person = Bootstrap(username=username, display_name=bootstrap)
            if not conn.scalar(text("SELECT version FROM agent_config_heads WHERE role_code='req_analyst' FOR UPDATE")):
                raise ValueError("初始化正在进行")
            if conn.scalar(text("SELECT COUNT(*) FROM users WHERE role='ADMIN' AND demo=0")):
                raise ValueError("已存在管理员")
            uid = conn.execute(text("""
                INSERT INTO users(username,display_name,password_hash,role)
                VALUES (:username,:display_name,:digest,'ADMIN')
            """), {**person.model_dump(), "digest": digest}).lastrowid
            version, action = 0, "BOOTSTRAP_ADMIN"
        else:
            row = conn.execute(text("""
                SELECT id,version FROM users WHERE username=:username AND demo=0
                AND NOT active AND NOT credential_ready AND role<>'ADMIN' FOR UPDATE
            """), {"username": username}).first()
            if not row:
                raise ValueError("账号不存在或已经初始化")
            uid, version = row
            action = "INITIALIZE_CREDENTIAL"
            conn.execute(text("""
                UPDATE users SET password_hash=:digest,credential_ready=1,version=version+1 WHERE id=:uid
            """), {"digest": digest, "uid": uid})
        audit(conn, uuid4().hex, None, action, "users", uid, "SUCCESS", "LOCAL", version, version+1)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("username")
    parser.add_argument("--bootstrap", metavar="DISPLAY_NAME")
    args = parser.parse_args()
    if not sys.stdin.isatty() or Settings.load().demo:
        parser.error("仅限标准环境本机交互终端")
    password = getpass.getpass("请本人输入口令：")
    if password != getpass.getpass("再次输入："):
        parser.error("两次输入不一致")
    engine = database()
    try:
        initialize(engine, args.username, password, bootstrap=args.bootstrap)
    except Exception:
        parser.error("初始化失败，请核对账号状态、口令长度及数据库")
    finally:
        engine.dispose()
    print("已初始化。师生账号仍须管理员启用。")


if __name__ == "__main__":
    main()
