"""从正式版本读取正文、来源和签发主体，审查意见随业务事务冻结。"""
from datetime import datetime

from fastapi import HTTPException
from sqlalchemy import Connection, RowMapping, text


def latest_srs(conn: Connection, pid: int) -> RowMapping | None:
    """项目概览只需正式需求引用，无需读取历次报告。"""
    return conn.execute(text("""
        SELECT id,version FROM documents WHERE project_id=:p AND kind='SRS'
        ORDER BY version DESC LIMIT 1
    """), {"p": pid}).mappings().first()


def documents(conn: Connection, pid: int, doc_id: int | None = None):
    body = ",d.markdown" if doc_id is not None else ""
    sql = f"""
        SELECT d.id,d.kind,COALESCE(d.revision,d.plan_version,d.version) AS version,
            d.version AS requirement_version,d.plan_version,d.task_id,d.submission_id,d.run_id,
            d.created_at,CASE d.kind WHEN 'SRS' THEN v.confirmed_by
                WHEN 'ARCHITECTURE' THEN pg.decided_by WHEN 'WBS' THEN pg.decided_by ELSE d.issuer_id END AS issuer_id,
            COALESCE(NULLIF(d.source_ref,''),CONCAT('gate/',COALESCE(p.gate_id,v.gate_id))) AS source_ref,
            v.title, NOT EXISTS(SELECT 1 FROM documents n WHERE n.project_id=d.project_id
                AND n.kind=d.kind AND n.task_id <=> d.task_id
                AND COALESCE(n.revision,n.plan_version,n.version)>
                    COALESCE(d.revision,d.plan_version,d.version)) AS is_current
            {body}
        FROM documents d JOIN requirement_versions v ON v.project_id=d.project_id AND v.version=d.version
        LEFT JOIN plan_versions p ON p.project_id=d.project_id AND p.version=d.plan_version
        LEFT JOIN workflow_gates pg ON pg.project_id=p.project_id AND pg.id=p.gate_id
        WHERE d.project_id=:pid AND d.kind IN ('SRS','ARCHITECTURE','WBS','REVIEW','WEEKLY','ACCEPTANCE')
    """
    if doc_id is None:
        return conn.execute(text(sql + " ORDER BY d.created_at DESC,d.id DESC"),
                            {"pid": pid}).mappings().all()
    row = conn.execute(text(sql + " AND d.id=:did"), {"pid": pid, "did": doc_id}).mappings().first()
    if not row:
        raise HTTPException(404, "NOT_FOUND")
    return row


def publish_review(conn: Connection, row: RowMapping, verdict: str, reason: str,
                   evidence: list, teacher: int | None, at: datetime, run_id: int | None = None) -> int:
    """同一任务连续编号，规则待复核意见和教师决定分别保留。"""
    args = {"p": row.project_id, "t": row.task_id}
    revision = conn.scalar(text("""
        SELECT COALESCE(MAX(revision),0)+1 FROM documents
        WHERE project_id=:p AND kind='REVIEW' AND task_id=:t
    """), args)
    author = f"教师 #{teacher}" if teacher else "本地审查规则"
    if run_id:
        author = f"质量审查建议 · 运行 #{run_id}"
    refs = "、".join(item["id"] for item in evidence)
    md = (f"# {row.task_id} 审查报告 v{revision}\n\n"
          f"提交 #{row.id}（v{row.version_no}） · 第 {row.round_no} 轮 · {author}\n\n"
          f"结论：{verdict}\n\n{reason}\n\n证据：{refs}\n\nSHA-256：{row.sha256}\n")
    for item in evidence:
        if advice := item.get("advice"):
            unit = "段" if item.get("unit") == "paragraph" else "页"
            md += f"\n## 质量审查建议 · 运行 #{advice['run_id']}\n"
            for finding in advice["findings"]:
                md += (f"\n- {finding['check_id']} · {finding['observation']} · "
                       f"{finding['section']}（第 {finding['position']} {unit}）\n"
                       f"  {finding['reason']}\n  {finding['suggestion']}\n")
    return conn.execute(text("""
        INSERT INTO documents(project_id,kind,version,plan_version,markdown,created_at,
            source_ref,revision,task_id,submission_id,issuer_id,run_id)
        SELECT :p,'REVIEW',v.requirement_version,t.plan_version,:md,:at,:ref,:rev,:t,:s,:u,:rid
        FROM tasks t JOIN plan_versions v ON v.project_id=t.project_id AND v.version=t.plan_version
        WHERE t.project_id=:p AND t.task_id=:t
    """), {**args, "md": md, "at": at, "ref": f"review/{run_id}" if run_id else f"{row.id}/{row.round_no}/{verdict}",
           "rev": revision, "s": row.id, "u": teacher, "rid": run_id}).lastrowid
