"""需求草案复核、裁决回执与已确认版本。"""
from alembic import op

revision = "0003_srs"
down_revision = "0002_requirement_runs"


def upgrade():
    op.execute("""
        CREATE TABLE workflow_gates (
            id BIGINT PRIMARY KEY AUTO_INCREMENT,
            project_id BIGINT NOT NULL,
            run_id BIGINT NOT NULL UNIQUE,
            gate_kind VARCHAR(32) NOT NULL,
            draft_version INT UNSIGNED NOT NULL,
            draft JSON NOT NULL,
            review JSON NOT NULL,
            status ENUM('PENDING_CONFIRM','REJECTED','SUPERSEDED','ACCEPTED') NOT NULL,
            active_slot BIGINT GENERATED ALWAYS AS
                (IF(status='PENDING_CONFIRM',project_id,NULL)) STORED,
            created_at DATETIME(6) NOT NULL,
            decided_at DATETIME(6),
            decided_by BIGINT,
            feedback TEXT,
            decision_key VARCHAR(128) CHARACTER SET ascii COLLATE ascii_bin,
            decision_hash BINARY(32),
            decision_result JSON,
            UNIQUE (project_id,id),
            UNIQUE (active_slot,gate_kind),
            UNIQUE (project_id,gate_kind,draft_version),
            UNIQUE (project_id,decided_by,decision_key),
            FOREIGN KEY (project_id,run_id) REFERENCES agent_runs(project_id,id),
            FOREIGN KEY (decided_by) REFERENCES users(id),
            CHECK (draft_version > 0),
            CHECK (status <> 'REJECTED' OR (feedback IS NOT NULL AND CHAR_LENGTH(TRIM(feedback))>0))
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)
    op.execute("""
        CREATE TABLE requirement_versions (
            project_id BIGINT NOT NULL,
            version INT UNSIGNED NOT NULL,
            gate_id BIGINT NOT NULL UNIQUE,
            title VARCHAR(160) NOT NULL,
            scope TEXT NOT NULL,
            confirmed_by BIGINT NOT NULL,
            confirmed_at DATETIME(6) NOT NULL,
            PRIMARY KEY (project_id,version),
            FOREIGN KEY (project_id,gate_id) REFERENCES workflow_gates(project_id,id),
            FOREIGN KEY (confirmed_by) REFERENCES users(id)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)
    op.execute("""
        CREATE TABLE requirement_items (
            project_id BIGINT NOT NULL,
            version INT UNSIGNED NOT NULL,
            item_id VARCHAR(32) NOT NULL,
            kind VARCHAR(32) NOT NULL,
            body TEXT NOT NULL,
            related_ids JSON NOT NULL,
            PRIMARY KEY (project_id,version,item_id),
            FOREIGN KEY (project_id,version) REFERENCES requirement_versions(project_id,version)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)
    op.execute("""
        CREATE TABLE documents (
            id BIGINT PRIMARY KEY AUTO_INCREMENT,
            project_id BIGINT NOT NULL,
            kind VARCHAR(32) NOT NULL,
            version INT UNSIGNED NOT NULL,
            markdown MEDIUMTEXT NOT NULL,
            created_at DATETIME(6) NOT NULL,
            UNIQUE (project_id,kind,version),
            FOREIGN KEY (project_id,version) REFERENCES requirement_versions(project_id,version)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)


def downgrade():
    for table in ("documents", "requirement_items", "requirement_versions", "workflow_gates"):
        op.drop_table(table)
