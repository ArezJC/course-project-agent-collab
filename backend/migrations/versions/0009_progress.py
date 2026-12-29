"""风险连续期、巡检、文档来源与冻结的角色版本。"""
from alembic import op

revision = "0009_progress"
down_revision = "0008_delivery"


def upgrade():
    op.execute("ALTER TABLE courses ADD time_zone VARCHAR(64) NOT NULL DEFAULT 'Asia/Shanghai'")
    op.execute("ALTER TABLE agent_runs ADD role_versions JSON")
    op.execute("""
        ALTER TABLE documents
        ADD source_ref VARCHAR(80) NOT NULL DEFAULT '',
        ADD revision INT UNSIGNED, ADD task_id VARCHAR(16), ADD submission_id BIGINT,
        ADD issuer_id BIGINT, ADD run_id BIGINT,
        ADD UNIQUE uq_source(project_id,kind,version,source_ref),
        ADD UNIQUE uq_doc(project_id,id),
        ADD CONSTRAINT fk_document_task_id FOREIGN KEY(project_id,task_id) REFERENCES tasks(project_id,task_id),
        ADD CONSTRAINT fk_document_submission_id FOREIGN KEY(project_id,submission_id) REFERENCES submissions(project_id,id),
        ADD CONSTRAINT fk_document_run_id FOREIGN KEY(project_id,run_id) REFERENCES agent_runs(project_id,id),
        ADD CONSTRAINT fk_document_issuer_id FOREIGN KEY(issuer_id) REFERENCES users(id)
    """)
    op.execute("ALTER TABLE documents DROP INDEX project_id")
    # 旧轮次只迁移仍可核实的最后意见，不推断曾被覆盖的文字。
    op.execute("""
        INSERT INTO documents(project_id,kind,version,plan_version,markdown,created_at,
            source_ref,revision,task_id,submission_id,issuer_id)
        SELECT s.project_id,'REVIEW',v.requirement_version,t.plan_version,
            CONCAT('# ',s.task_id,' 审查报告',CHAR(10,10),'提交 #',s.id,' · 第 ',r.round_no,
                ' 轮 · ',r.verdict,CHAR(10,10),r.reason,CHAR(10,10),'SHA-256 ',s.sha256,CHAR(10)),
            r.decided_at,CONCAT(s.id,'/',r.round_no,'/',r.verdict),
            ROW_NUMBER() OVER (PARTITION BY s.project_id,s.task_id ORDER BY r.decided_at,s.id,r.round_no),
            s.task_id,s.id,r.teacher_id
        FROM review_rounds r JOIN submissions s ON s.project_id=r.project_id AND s.id=r.submission_id
        JOIN tasks t ON t.project_id=s.project_id AND t.task_id=s.task_id
        JOIN plan_versions v ON v.project_id=t.project_id AND v.version=t.plan_version
        WHERE r.decided_at IS NOT NULL
    """)
    op.execute("""
        CREATE TABLE inspections (
            project_id BIGINT PRIMARY KEY, checked_at DATETIME(6),
            failed_at DATETIME(6), FOREIGN KEY(project_id) REFERENCES projects(id)
        ) ENGINE=InnoDB
    """)
    op.execute("""
        CREATE TABLE risk_periods (
            id BIGINT AUTO_INCREMENT PRIMARY KEY, project_id BIGINT NOT NULL,
            task_id VARCHAR(16) NOT NULL, kind ENUM('DUE','OVERDUE','BLOCKED') NOT NULL,
            opened_at DATETIME(6) NOT NULL, closed_at DATETIME(6),
            active BOOLEAN GENERATED ALWAYS AS (IF(closed_at IS NULL,1,NULL)) STORED,
            UNIQUE(project_id,task_id,kind,active), UNIQUE(project_id,id),
            FOREIGN KEY(project_id,task_id) REFERENCES tasks(project_id,task_id)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)
    op.execute("""
        CREATE TABLE risk_events (
            id BIGINT AUTO_INCREMENT PRIMARY KEY, project_id BIGINT NOT NULL, risk_id BIGINT NOT NULL,
            action ENUM('OPEN','CHANGE','CLOSE') NOT NULL, facts JSON NOT NULL,
            advice VARCHAR(500), role_versions JSON NOT NULL, created_at DATETIME(6) NOT NULL,
            INDEX(project_id,risk_id,id),
            FOREIGN KEY(project_id,risk_id) REFERENCES risk_periods(project_id,id)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)


def downgrade():
    # 已生成的正式报告无法无损降级。
    if op.get_bind().exec_driver_sql(
        "SELECT id FROM documents WHERE kind IN ('REVIEW','WEEKLY') LIMIT 1"
    ).first():
        raise RuntimeError("已有正式报告，请使用配套备份还原")
    op.execute("ALTER TABLE documents ADD UNIQUE project_id(project_id,kind,version)")
    for table in ("risk_events", "risk_periods", "inspections"):
        op.drop_table(table)
    op.execute("""
        ALTER TABLE documents DROP FOREIGN KEY fk_document_task_id,
        DROP FOREIGN KEY fk_document_submission_id, DROP FOREIGN KEY fk_document_run_id,
        DROP FOREIGN KEY fk_document_issuer_id, DROP INDEX uq_doc, DROP INDEX uq_source,
        DROP COLUMN source_ref, DROP COLUMN revision, DROP COLUMN task_id,
        DROP COLUMN submission_id, DROP COLUMN issuer_id, DROP COLUMN run_id
    """)
    op.execute("ALTER TABLE agent_runs DROP COLUMN role_versions")
    op.execute("ALTER TABLE courses DROP COLUMN time_zone")
