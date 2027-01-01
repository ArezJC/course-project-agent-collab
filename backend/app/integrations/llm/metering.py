"""按 UTC 自然月计量。scope_id=0 为全局，正数为项目。"""
from sqlalchemy import text

from app.common.clock import now


class ModelStop(Exception):
    """只能传入服务端定义的错误码，禁止携带供应商异常正文。"""


def reserve(conn, run_id, pid, number, role, amount, limits) -> None:
    stamp = now()
    params = {"period": stamp.date().replace(day=1), "rid": run_id, "pid": pid,
              "n": number, "role": role, "amount": amount, "now": stamp}
    if amount <= 0:
        raise ModelStop("INPUT_LIMIT")
    for scope, limit in zip((0, pid), limits, strict=True):
        values = {**params, "scope": scope, "limit": limit}
        conn.execute(text("""
            INSERT INTO model_budgets(period,scope_id,token_limit)
            VALUES (:period,:scope,:limit) ON DUPLICATE KEY UPDATE token_limit=:limit
        """), values)
        changed = conn.execute(text("""
            UPDATE model_budgets SET reserved=reserved+:amount
            WHERE period=:period AND scope_id=:scope AND paused=0
                AND used+reserved+:amount<=token_limit
        """), values)
        if changed.rowcount != 1:
            # 调用方在事务外捕获异常，两层预留一并回滚。
            raise ModelStop("BUDGET_EXCEEDED")
    conn.execute(text("""
        INSERT INTO model_attempts
            (run_id,attempt_no,project_id,role_code,period,state,reserved,created_at)
        VALUES (:rid,:n,:pid,:role,:period,'RESERVED',:amount,:now)
    """), params)


def mark_sent(conn, rid, number) -> None:
    changed = conn.execute(text("""
        UPDATE model_attempts SET state='SENT'
        WHERE run_id=:rid AND attempt_no=:n AND state='RESERVED'
    """), {"rid": rid, "n": number})
    if changed.rowcount != 1:
        raise ModelStop("ATTEMPT_CONFLICT")


def settle(conn, rid, number, usage, elapsed, outcome, *, unsent=False) -> bool:
    params = {"rid": rid, "n": number}
    row = conn.execute(text("""
        SELECT period,project_id,state,reserved FROM model_attempts
        WHERE run_id=:rid AND attempt_no=:n FOR UPDATE
    """), params).mappings().one()
    if row.state in ("SETTLED", "RELEASED") or (row.state == "UNKNOWN" and usage is None):
        return False
    if unsent and (usage is not None or not (row.state == "RESERVED" or
            (row.state == "SENT" and outcome == "NOT_SENT"))):
        raise ModelStop("ATTEMPT_CONFLICT")
    if usage is not None and (len(usage) != 2 or not all(
            type(v) is int and 0 <= v <= 2**31-1 for v in usage)):
        usage = None
    state = "RELEASED" if unsent else "UNKNOWN" if usage is None else "SETTLED"
    amount = sum(usage) if usage is not None else 0
    over = amount > row.reserved
    if state != "UNKNOWN":
        for scope in (0, row.project_id):
            changed = conn.execute(text("""
                UPDATE model_budgets SET reserved=reserved-:r,used=used+:a,
                    paused=IF(:over,1,paused)
                WHERE period=:period AND scope_id=:scope AND reserved>=:r
            """), {"scope": scope, "period": row.period, "r": row.reserved, "a": amount, "over": over})
            if changed.rowcount != 1:
                raise ModelStop("ACCOUNTING_CONFLICT")
    conn.execute(text("""
        UPDATE model_attempts SET state=:state,input_tokens=:i,output_tokens=:o,
               elapsed_ms=:ms,outcome=:outcome WHERE run_id=:rid AND attempt_no=:n
    """), {**params, "i": usage[0] if usage else None, "o": usage[1] if usage else None,
           "ms": elapsed, "outcome": outcome, "state": state})
    return over


def summary(conn, rid) -> list[dict]:
    return [dict(a) for a in conn.execute(text("""
        SELECT attempt_no,role_code,state,reserved,input_tokens,output_tokens,elapsed_ms,outcome
        FROM model_attempts WHERE run_id=:rid ORDER BY attempt_no
    """), {"rid": rid}).mappings()]


def estimate(attempt, pricing) -> str | None:
    """冻结单价为每百万 tokens 的整数元，金额按微元计算。"""
    if attempt["state"] != "SETTLED" or not pricing:
        return None
    micros = (attempt["input_tokens"] * pricing["input"]
              + attempt["output_tokens"] * pricing["output"])
    return f"{micros // 1000000}.{micros % 1000000:06d}"


def fail(conn, rid: int, code: str) -> None:
    """取消运行并结清未发送或状态未知的尝试，保留已结算用量。"""
    changed = conn.execute(text("""
        UPDATE agent_runs SET status='FAILED'
        WHERE id=:r AND mode='REAL' AND status IN ('QUEUED','RUNNING')
    """), {"r": rid})
    if changed.rowcount:
        conn.execute(text("UPDATE model_jobs SET error_code=:code WHERE run_id=:r"),
                     {"code": code, "r": rid})
        for a in summary(conn, rid):
            if a["state"] in ("RESERVED", "SENT"):
                settle(conn, rid, a["attempt_no"], None, 0, code,
                       unsent=a["state"] == "RESERVED")
