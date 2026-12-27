"""锁定需求上的规划、任务批次及验收映射。"""
from alembic import op

revision = "0005_planning"
down_revision = "0004_model_usage"


def upgrade():
    op.execute("""
        ALTER TABLE project_members
        ADD weekly_hours SMALLINT UNSIGNED NOT NULL DEFAULT 8,
        ADD skills JSON NULL
    """)
    op.execute("""
        CREATE TABLE plan_versions (
            project_id BIGINT NOT NULL, version INT UNSIGNED NOT NULL,
            requirement_version INT UNSIGNED NOT NULL, gate_id BIGINT NOT NULL UNIQUE,
            contract_ref VARCHAR(48) NOT NULL, confirmed_at DATETIME(6) NOT NULL,
            PRIMARY KEY(project_id,version),
            UNIQUE(project_id,requirement_version),
            FOREIGN KEY(project_id,gate_id) REFERENCES workflow_gates(project_id,id),
            FOREIGN KEY(project_id,requirement_version) REFERENCES requirement_versions(project_id,version)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)
    op.execute("""
        ALTER TABLE documents ADD plan_version INT UNSIGNED,
        ADD CONSTRAINT fk_document_plan FOREIGN KEY(project_id,plan_version)
        REFERENCES plan_versions(project_id,version)
    """)
    op.execute("""
        CREATE TABLE tasks (
            project_id BIGINT NOT NULL, task_id VARCHAR(16) NOT NULL,
            plan_version INT UNSIGNED NOT NULL, task_version INT UNSIGNED NOT NULL DEFAULT 1,
            status VARCHAR(32) NOT NULL DEFAULT 'TODO',
            title VARCHAR(500) NOT NULL, task_type ENUM('SOURCE','REPORT') NOT NULL,
            delivery VARCHAR(500) NOT NULL, hours SMALLINT UNSIGNED NOT NULL,
            assignee_id BIGINT, due_at DATETIME NOT NULL, baseline JSON NOT NULL,
            PRIMARY KEY(project_id,task_id),
            INDEX(project_id,status), INDEX(assignee_id,due_at),
            FOREIGN KEY(project_id,plan_version) REFERENCES plan_versions(project_id,version),
            FOREIGN KEY(project_id,assignee_id) REFERENCES project_members(project_id,user_id),
            CHECK(hours BETWEEN 2 AND 8)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)
    op.execute("""
        CREATE TABLE task_dependencies (
            project_id BIGINT NOT NULL, task_id VARCHAR(16) NOT NULL, predecessor VARCHAR(16) NOT NULL,
            kind ENUM('HARD','SOFT') NOT NULL, contract_ref VARCHAR(48),
            PRIMARY KEY(project_id,task_id,predecessor),
            FOREIGN KEY(project_id,task_id) REFERENCES tasks(project_id,task_id),
            FOREIGN KEY(project_id,predecessor) REFERENCES tasks(project_id,task_id),
            CHECK(task_id<>predecessor),
            CHECK((kind='SOFT')=(contract_ref IS NOT NULL))
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)
    op.execute("""
        CREATE TABLE task_requirements (
            project_id BIGINT NOT NULL, task_id VARCHAR(16) NOT NULL,
            requirement_version INT UNSIGNED NOT NULL, item_id VARCHAR(32) NOT NULL,
            check_id VARCHAR(32) NOT NULL, check_text VARCHAR(500) NOT NULL,
            contribution VARCHAR(500) NOT NULL,
            PRIMARY KEY(project_id,task_id,requirement_version,check_id),
            FOREIGN KEY(project_id,task_id) REFERENCES tasks(project_id,task_id),
            FOREIGN KEY(project_id,requirement_version,item_id)
              REFERENCES requirement_items(project_id,version,item_id)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)


def downgrade():
    op.execute("ALTER TABLE documents DROP FOREIGN KEY fk_document_plan, DROP COLUMN plan_version")
    for table in ("task_requirements", "task_dependencies", "tasks", "plan_versions"):
        op.drop_table(table)
    op.execute("ALTER TABLE project_members DROP COLUMN weekly_hours, DROP COLUMN skills")
