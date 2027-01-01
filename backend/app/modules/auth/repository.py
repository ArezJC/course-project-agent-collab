from sqlalchemy import RowMapping, text


def account(conn, username, demo, *, lock=False) -> RowMapping | None:
    return conn.execute(text("""
        SELECT id,username,display_name,role,password_hash,auth_version,can_create_course FROM users
        WHERE username=:username AND active=1 AND demo=:demo AND credential_ready=1
    """ + (" FOR UPDATE" if lock else "")), {"username": username, "demo": demo}).mappings().first()
