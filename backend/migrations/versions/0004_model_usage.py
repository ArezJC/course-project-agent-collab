"""真实模型作业、两级月度额度与尝试明细。"""
from alembic import op

revision = "0004_model_usage"
down_revision = "0003_srs"


def upgrade():
    op.execute("""
        CREATE TABLE model_jobs (
            run_id BIGINT PRIMARY KEY,
            project_id BIGINT NOT NULL,
            config_version CHAR(64) CHARACTER SET ascii NOT NULL,
            model VARCHAR(160) NOT NULL,
            stage_version INT UNSIGNED NOT NULL,
            context JSON NOT NULL,
            expires_at DATETIME(6) NOT NULL,
            error_code VARCHAR(64),
            FOREIGN KEY (project_id,run_id) REFERENCES agent_runs(project_id,id),
            INDEX (expires_at)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)
    op.execute("""
        CREATE TABLE model_budgets (
            period DATE NOT NULL,
            scope_id BIGINT NOT NULL,
            token_limit BIGINT UNSIGNED NOT NULL,
            used BIGINT UNSIGNED NOT NULL DEFAULT 0,
            reserved BIGINT UNSIGNED NOT NULL DEFAULT 0,
            paused BOOLEAN NOT NULL DEFAULT FALSE,
            PRIMARY KEY (period,scope_id)
        ) ENGINE=InnoDB
    """)
    op.execute("""
        CREATE TABLE model_attempts (
            run_id BIGINT NOT NULL,
            attempt_no INT UNSIGNED NOT NULL,
            project_id BIGINT NOT NULL,
            role_code VARCHAR(48) NOT NULL,
            period DATE NOT NULL,
            state ENUM('RESERVED','SENT','SETTLED','RELEASED','UNKNOWN') NOT NULL,
            reserved BIGINT UNSIGNED NOT NULL,
            input_tokens BIGINT UNSIGNED,
            output_tokens BIGINT UNSIGNED,
            elapsed_ms INT UNSIGNED,
            outcome VARCHAR(64),
            created_at DATETIME(6) NOT NULL,
            PRIMARY KEY (run_id,attempt_no),
            FOREIGN KEY (run_id) REFERENCES model_jobs(run_id),
            FOREIGN KEY (project_id,run_id) REFERENCES agent_runs(project_id,id),
            INDEX (project_id,period)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)


def downgrade():
    for table in ("model_attempts", "model_budgets", "model_jobs"):
        op.drop_table(table)
