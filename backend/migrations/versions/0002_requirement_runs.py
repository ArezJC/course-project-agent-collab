"""演示需求追问。运行本身作为不可变的项目级命令回执。"""
from alembic import op

revision = "0002_requirement_runs"
down_revision = "0001_foundation"


def upgrade():
    op.execute("""
        CREATE TABLE agent_runs (
            id BIGINT PRIMARY KEY AUTO_INCREMENT,
            project_id BIGINT NOT NULL,
            actor_id BIGINT NOT NULL,
            role_code VARCHAR(48) NOT NULL,
            action VARCHAR(48) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
            mode VARCHAR(24) NOT NULL,
            status VARCHAR(32) NOT NULL,
            input_revision INT UNSIGNED NOT NULL,
            context_run_id BIGINT,
            user_input TEXT,
            result JSON NOT NULL,
            request_key VARCHAR(128) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
            body_hash BINARY(32) NOT NULL,
            created_at DATETIME(6) NOT NULL,
            UNIQUE (project_id,actor_id,action,request_key),
            UNIQUE (project_id,role_code,input_revision),
            UNIQUE (project_id,id),
            FOREIGN KEY (project_id) REFERENCES projects(id),
            FOREIGN KEY (actor_id) REFERENCES users(id),
            FOREIGN KEY (project_id,context_run_id) REFERENCES agent_runs(project_id,id),
            CHECK (input_revision > 0),
            CHECK ((context_run_id IS NULL AND user_input IS NULL) OR
                   (context_run_id IS NOT NULL AND user_input IS NOT NULL
                    AND CHAR_LENGTH(TRIM(user_input)) BETWEEN 1 AND 4000))
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)


def downgrade():
    op.drop_table("agent_runs")
