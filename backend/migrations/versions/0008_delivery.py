"""正式交付与审查轮次。验证取件和正式取件使用不同目标槽。"""
from alembic import op

revision = "0008_delivery"
down_revision = "0007_collaboration"


def upgrade():
    op.execute("""
        ALTER TABLE snapshot_jobs
        ADD task_id VARCHAR(16), ADD task_version INT UNSIGNED,
        ADD CONSTRAINT fk_capture_task FOREIGN KEY (project_id,task_id) REFERENCES tasks(project_id,task_id),
        MODIFY active_slot BIGINT GENERATED ALWAYS AS
            (IF(task_id IS NULL AND status IN ('QUEUED','RUNNING'),project_id,NULL)) STORED,
        ADD active_task VARCHAR(16) GENERATED ALWAYS AS
            (IF(status IN ('QUEUED','RUNNING'),task_id,NULL)) STORED,
        ADD UNIQUE uq_active_task(project_id,active_task)
    """)
    op.execute("""
        CREATE TABLE submissions (
            id BIGINT PRIMARY KEY AUTO_INCREMENT, project_id BIGINT NOT NULL,
            task_id VARCHAR(16) NOT NULL, version_no INT UNSIGNED NOT NULL,
            actor_id BIGINT NOT NULL, task_version INT UNSIGNED NOT NULL,
            job_id BIGINT UNIQUE, format ENUM('zip','docx','pdf') NOT NULL,
            object_key VARCHAR(150) NOT NULL UNIQUE, size_bytes INT UNSIGNED NOT NULL,
            sha256 CHAR(64) NOT NULL, created_at DATETIME(6) NOT NULL,
            comparison JSON, withdrawn BOOLEAN NOT NULL DEFAULT FALSE,
            UNIQUE(project_id,task_id,version_no), UNIQUE(project_id,id),
            FOREIGN KEY(project_id,task_id) REFERENCES tasks(project_id,task_id),
            FOREIGN KEY(project_id,actor_id) REFERENCES project_members(project_id,user_id),
            FOREIGN KEY(project_id,job_id) REFERENCES snapshot_jobs(project_id,id)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)
    op.execute("""
        CREATE TABLE review_rounds (
            project_id BIGINT NOT NULL, submission_id BIGINT NOT NULL,
            round_no INT UNSIGNED NOT NULL,
            verdict ENUM('QUEUED','INCONCLUSIVE','FAIL','PASS','WITHDRAWN') NOT NULL,
            evidence JSON NOT NULL, reason VARCHAR(500) NOT NULL, teacher_id BIGINT,
            created_at DATETIME(6) NOT NULL, decided_at DATETIME(6),
            PRIMARY KEY(project_id,submission_id,round_no),
            FOREIGN KEY(project_id,submission_id) REFERENCES submissions(project_id,id),
            FOREIGN KEY(teacher_id) REFERENCES users(id)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)


def downgrade():
    op.drop_table("review_rounds")
    op.drop_table("submissions")
    op.execute("""
        ALTER TABLE snapshot_jobs DROP FOREIGN KEY fk_capture_task,
        DROP INDEX uq_active_task, DROP COLUMN active_task,
        MODIFY active_slot BIGINT GENERATED ALWAYS AS
            (IF(status IN ('QUEUED','RUNNING'),project_id,NULL)) STORED,
        DROP COLUMN task_id, DROP COLUMN task_version
    """)
