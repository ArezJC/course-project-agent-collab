"""平台管理、授权代次和运行配置。切换前停服并排空作业。"""
from alembic import op
from sqlalchemy import text

revision = "0013_admin"
down_revision = "0012_topics"


def upgrade():
    for table, parent, field in (("colleges", None, None), ("majors", "colleges", "college_id"),
                                 ("classes", "majors", "major_id")):
        ref = f"{field} BIGINT NOT NULL, FOREIGN KEY ({field}) REFERENCES {parent}(id)," if parent else ""
        prefix = field + "," if parent else ""
        op.execute(f"""
            CREATE TABLE {table} (
                id BIGINT PRIMARY KEY AUTO_INCREMENT, code VARCHAR(40) NOT NULL,
                name VARCHAR(100) NOT NULL, active BOOLEAN NOT NULL DEFAULT TRUE,
                version INT UNSIGNED NOT NULL DEFAULT 1, {ref}
                UNIQUE ({prefix}code), INDEX ({prefix}active,id)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        """)
    op.execute("""
        ALTER TABLE users ADD version INT UNSIGNED NOT NULL DEFAULT 1,
        ADD auth_version INT UNSIGNED NOT NULL DEFAULT 1,
        ADD credential_ready BOOLEAN NOT NULL DEFAULT TRUE,
        ADD can_create_course BOOLEAN NOT NULL DEFAULT FALSE,
        ADD college_id BIGINT, ADD class_id BIGINT,
        ADD CONSTRAINT fk_user_college FOREIGN KEY (college_id) REFERENCES colleges(id),
        ADD CONSTRAINT fk_user_class FOREIGN KEY (class_id) REFERENCES classes(id),
        ADD CONSTRAINT chk_user_ready CHECK (credential_ready OR NOT active),
        ADD CONSTRAINT chk_user_college CHECK (role='TEACHER' OR (college_id IS NULL AND NOT can_create_course)),
        ADD CONSTRAINT chk_user_class CHECK (role='STUDENT' OR class_id IS NULL),
        ADD INDEX idx_admin_users (demo,role,active,id)
    """)
    op.execute("UPDATE users SET can_create_course=1 WHERE role='TEACHER'")
    op.execute("DELETE FROM browser_sessions")
    op.execute("""
        CREATE TABLE admin_audit_events (
            id BIGINT PRIMARY KEY AUTO_INCREMENT, occurred_at DATETIME(6) NOT NULL,
            actor_id BIGINT, action VARCHAR(64) NOT NULL, target_type VARCHAR(48) NOT NULL,
            target_id VARCHAR(64), request_id CHAR(32) NOT NULL, result VARCHAR(20) NOT NULL,
            reason_code VARCHAR(64) NOT NULL, before_version INT UNSIGNED, after_version INT UNSIGNED,
            INDEX (request_id), INDEX (occurred_at,id), INDEX (actor_id,id)
        ) ENGINE=InnoDB
    """)
    op.execute("""
        CREATE TABLE system_faults (
            id BIGINT PRIMARY KEY AUTO_INCREMENT, occurred_at DATETIME(6) NOT NULL,
            request_id CHAR(32) NOT NULL, component VARCHAR(32) NOT NULL,
            level VARCHAR(12) NOT NULL, error_code VARCHAR(64) NOT NULL,
            INDEX (request_id), INDEX (occurred_at,id)
        ) ENGINE=InnoDB
    """)
    op.execute("""
        CREATE TABLE admin_command_receipts (
            actor_id BIGINT NOT NULL, action VARCHAR(64) NOT NULL,
            request_key VARCHAR(128) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
            body_hash BINARY(32) NOT NULL, target_id VARCHAR(64) NOT NULL,
            version INT UNSIGNED NOT NULL, PRIMARY KEY(actor_id,action,request_key),
            FOREIGN KEY (actor_id) REFERENCES users(id)
        ) ENGINE=InnoDB
    """)
    op.execute("""
        CREATE TABLE agent_config_versions (
            role_code VARCHAR(48) NOT NULL, version INT UNSIGNED NOT NULL,
            instruction_version VARCHAR(64) NOT NULL, model_id VARCHAR(64) NOT NULL,
            max_input_tokens INT UNSIGNED NOT NULL, max_output_tokens INT UNSIGNED NOT NULL,
            timeout_ms INT UNSIGNED NOT NULL, published_by BIGINT, published_at DATETIME(6) NOT NULL,
            PRIMARY KEY (role_code,version), FOREIGN KEY (published_by) REFERENCES users(id)
        ) ENGINE=InnoDB
    """)
    op.execute("""
        CREATE TABLE agent_config_heads (
            role_code VARCHAR(48) PRIMARY KEY, version INT UNSIGNED NOT NULL,
            FOREIGN KEY (role_code,version) REFERENCES agent_config_versions(role_code,version)
        ) ENGINE=InnoDB
    """)
    for role, instruction in (("req_analyst", "srs-v1"), ("arch_planner", "plan-v1"),
                              ("dev_assistant", "assistance-v2"), ("quality_reviewer", "review-v2"),
                              ("progress_supervisor", "progress-v1")):
        op.get_bind().execute(text("""
            INSERT INTO agent_config_versions VALUES
            (:role,1,:instruction,'deepseek-flash',16000,2048,40000,NULL,UTC_TIMESTAMP(6))
        """), {"role": role, "instruction": instruction})
    op.execute("INSERT INTO agent_config_heads SELECT role_code,version FROM agent_config_versions")
    op.execute("ALTER TABLE agent_runs ADD actor_auth_version INT UNSIGNED")
    op.execute("""
        CREATE TABLE run_agent_configs (
            run_id BIGINT NOT NULL, role_code VARCHAR(48) NOT NULL, version INT UNSIGNED NOT NULL,
            PRIMARY KEY(run_id,role_code), FOREIGN KEY (run_id) REFERENCES agent_runs(id),
            FOREIGN KEY (role_code,version) REFERENCES agent_config_versions(role_code,version)
        ) ENGINE=InnoDB
    """)


def downgrade():
    if op.get_bind().scalar(text("""
        SELECT EXISTS(SELECT 1 FROM admin_audit_events) OR EXISTS(SELECT 1 FROM run_agent_configs)
            OR EXISTS(SELECT 1 FROM colleges) OR EXISTS(SELECT 1 FROM agent_config_versions WHERE version>1)
            OR EXISTS(SELECT 1 FROM system_faults)
    """)):
        raise RuntimeError("已有平台数据，请停服并使用升级前备份恢复")
    for table in ("run_agent_configs", "agent_config_heads", "agent_config_versions",
                  "admin_command_receipts", "system_faults", "admin_audit_events"):
        op.drop_table(table)
    op.execute("ALTER TABLE agent_runs DROP COLUMN actor_auth_version")
    op.execute("""
        ALTER TABLE users DROP FOREIGN KEY fk_user_college, DROP FOREIGN KEY fk_user_class,
        DROP CHECK chk_user_ready, DROP CHECK chk_user_college, DROP CHECK chk_user_class,
        DROP INDEX idx_admin_users, DROP COLUMN college_id, DROP COLUMN class_id,
        DROP COLUMN credential_ready, DROP COLUMN can_create_course,
        DROP COLUMN auth_version, DROP COLUMN version
    """)
    for table in ("classes", "majors", "colleges"):
        op.drop_table(table)
