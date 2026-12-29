"""独立的集成取件、验收基线和教师决定。"""
from alembic import op

revision = "0010_acceptance"
down_revision = "0009_progress"


def upgrade():
    op.execute("ALTER TABLE snapshot_jobs ADD acceptance_hash CHAR(64)")
    op.execute("""
        CREATE TABLE acceptance_rounds (
            id BIGINT AUTO_INCREMENT PRIMARY KEY, project_id BIGINT NOT NULL,
            stage_version INT UNSIGNED NOT NULL, initiated_by BIGINT NOT NULL,
            created_at DATETIME(6) NOT NULL, baseline JSON NOT NULL,
            job_id BIGINT UNIQUE, object_key VARCHAR(150) UNIQUE,
            size_bytes INT UNSIGNED, sha256 CHAR(64),
            decision ENUM('ARCHIVE','RETURN_FOR_REWORK'), assessment JSON,
            decided_by BIGINT, decided_at DATETIME(6), document_id BIGINT,
            UNIQUE(project_id,stage_version),
            FOREIGN KEY(project_id,initiated_by) REFERENCES project_members(project_id,user_id),
            FOREIGN KEY(project_id,job_id) REFERENCES snapshot_jobs(project_id,id),
            FOREIGN KEY(project_id,document_id) REFERENCES documents(project_id,id),
            FOREIGN KEY(decided_by) REFERENCES users(id),
            CHECK((job_id IS NULL AND object_key IS NULL AND size_bytes IS NULL AND sha256 IS NULL)
                OR (job_id IS NOT NULL AND object_key IS NOT NULL AND size_bytes IS NOT NULL AND sha256 IS NOT NULL))
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)


def downgrade():
    op.drop_table("acceptance_rounds")
    op.execute("ALTER TABLE snapshot_jobs DROP COLUMN acceptance_hash")
