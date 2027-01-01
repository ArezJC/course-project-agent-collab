"""开发阶段需求修订、申诉补证与仓库平台隔离。"""
from alembic import op

revision = "0011_revisions"
down_revision = "0010_acceptance"


def upgrade():
    for table in ("repository_bindings", "repository_grants"):
        op.execute(f"ALTER TABLE {table} ADD platform ENUM('GITHUB','GITEE') NOT NULL DEFAULT 'GITHUB'")
    op.execute("""
        CREATE TABLE repository_pushes (
            project_id BIGINT NOT NULL, binding_version INT UNSIGNED NOT NULL,
            delivery CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
            digest BINARY(32) NOT NULL, branch VARCHAR(160) NOT NULL, sha CHAR(40) NOT NULL,
            sender BIGINT NOT NULL, member_id BIGINT, received_at DATETIME(6) NOT NULL,
            PRIMARY KEY(project_id,binding_version,delivery),
            UNIQUE(project_id,binding_version,digest),
            FOREIGN KEY(project_id,binding_version) REFERENCES repository_bindings(project_id,version),
            FOREIGN KEY(project_id,member_id) REFERENCES project_members(project_id,user_id)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)
    op.execute("ALTER TABLE submissions ADD reopened_version INT UNSIGNED")
    op.execute("""
        CREATE TABLE appeals (
            id BIGINT PRIMARY KEY AUTO_INCREMENT, project_id BIGINT NOT NULL,
            submission_id BIGINT NOT NULL, review_round INT UNSIGNED NOT NULL,
            task_version INT UNSIGNED NOT NULL, actor_id BIGINT NOT NULL,
            reason VARCHAR(300) NOT NULL, created_at DATETIME(6) NOT NULL,
            object_key VARCHAR(150) NOT NULL UNIQUE, size_bytes INT UNSIGNED NOT NULL,
            sha256 CHAR(64) NOT NULL,
            status ENUM('PENDING','ACCEPTED','REJECTED','SUPERSEDED') NOT NULL,
            decided_by BIGINT, reply VARCHAR(300), decided_at DATETIME(6),
            UNIQUE(project_id,submission_id,review_round),
            FOREIGN KEY(project_id,submission_id,review_round)
                REFERENCES review_rounds(project_id,submission_id,round_no),
            FOREIGN KEY(project_id,actor_id) REFERENCES project_members(project_id,user_id),
            FOREIGN KEY(decided_by) REFERENCES users(id)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)
    op.execute("""
        CREATE TABLE requirement_changes (
            id BIGINT PRIMARY KEY AUTO_INCREMENT, project_id BIGINT NOT NULL,
            actor_id BIGINT NOT NULL, created_at DATETIME(6) NOT NULL,
            proposal JSON NOT NULL, status ENUM('PENDING','ACCEPTED','CANCELLED') NOT NULL,
            decided_by BIGINT, decided_at DATETIME(6),
            active_slot BIGINT GENERATED ALWAYS AS (IF(status='PENDING',project_id,NULL)) STORED UNIQUE,
            FOREIGN KEY(project_id,actor_id) REFERENCES project_members(project_id,user_id),
            FOREIGN KEY(decided_by) REFERENCES users(id)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)


def downgrade():
    op.drop_table("repository_pushes")
    for table in ("repository_bindings", "repository_grants"):
        op.execute(f"ALTER TABLE {table} DROP COLUMN platform")
    op.drop_table("requirement_changes")
    op.drop_table("appeals")
    op.execute("ALTER TABLE submissions DROP COLUMN reopened_version")
