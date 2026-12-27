"""项目仓库的授权、绑定历史、验证作业及私有快照。"""
from alembic import op

revision = "0006_snapshots"
down_revision = "0005_planning"


def upgrade():
    op.execute("""
        CREATE TABLE repository_grants (
            project_id BIGINT NOT NULL, actor_id BIGINT NOT NULL,
            request_id CHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL UNIQUE,
            repository VARCHAR(140) NOT NULL, expires_at DATETIME(6) NOT NULL,
            member_version INT UNSIGNED NOT NULL,
            PRIMARY KEY(project_id,actor_id),
            FOREIGN KEY(project_id,actor_id) REFERENCES project_members(project_id,user_id)
        ) ENGINE=InnoDB
    """)
    op.execute("""
        CREATE TABLE repository_bindings (
            project_id BIGINT NOT NULL, version INT UNSIGNED NOT NULL,
            actor_id BIGINT NOT NULL, repository VARCHAR(140) NOT NULL,
            default_branch VARCHAR(160) NOT NULL, revoked BOOLEAN NOT NULL,
            created_at DATETIME(6) NOT NULL, PRIMARY KEY(project_id,version),
            FOREIGN KEY(project_id,actor_id) REFERENCES project_members(project_id,user_id)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)
    op.execute("""
        CREATE TABLE snapshot_jobs (
            id BIGINT PRIMARY KEY AUTO_INCREMENT, project_id BIGINT NOT NULL,
            actor_id BIGINT NOT NULL, binding_version INT UNSIGNED NOT NULL,
            stage_version INT UNSIGNED NOT NULL, member_version INT UNSIGNED NOT NULL,
            branch VARCHAR(160) NOT NULL, sha CHAR(40) NOT NULL,
            request_key VARCHAR(128) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
            body_hash BINARY(32) NOT NULL, created_at DATETIME(6) NOT NULL,
            status ENUM('QUEUED','RUNNING','SUCCEEDED','STALE','FAILED') NOT NULL,
            attempt_no INT UNSIGNED NOT NULL DEFAULT 0, lease_until DATETIME(6) NOT NULL,
            error_code VARCHAR(48),
            active_slot BIGINT GENERATED ALWAYS AS
                (IF(status IN ('QUEUED','RUNNING'),project_id,NULL)) STORED UNIQUE,
            UNIQUE(project_id,id), UNIQUE(project_id,actor_id,request_key),
            FOREIGN KEY(project_id,actor_id) REFERENCES project_members(project_id,user_id),
            FOREIGN KEY(project_id,binding_version) REFERENCES repository_bindings(project_id,version)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)
    op.execute("""
        CREATE TABLE verification_snapshots (
            project_id BIGINT NOT NULL, job_id BIGINT NOT NULL,
            object_key VARCHAR(150) NOT NULL UNIQUE, size_bytes INT UNSIGNED NOT NULL,
            sha256 CHAR(64) NOT NULL, created_at DATETIME(6) NOT NULL,
            PRIMARY KEY(project_id,job_id),
            FOREIGN KEY(project_id,job_id) REFERENCES snapshot_jobs(project_id,id)
        ) ENGINE=InnoDB
    """)


def downgrade():
    for name in ("verification_snapshots", "snapshot_jobs", "repository_bindings", "repository_grants"):
        op.drop_table(name)
