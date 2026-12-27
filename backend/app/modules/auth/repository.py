from sqlalchemy import RowMapping, text


def account(conn, username, demo) -> RowMapping | None:
    return conn.execute(text("""
        SELECT id,username,display_name,role,password_hash FROM users
        WHERE username=:username AND active=1 AND demo=:demo
    """), {"username": username, "demo": demo}).mappings().first()
