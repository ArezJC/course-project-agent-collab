"""课程策略、个人画像、组长交接、任务开始及可追溯的协作事件。"""
from alembic import op

revision = "0007_collaboration"
down_revision = "0006_snapshots"


def upgrade():
    op.execute("""
        ALTER TABLE courses ADD policy ENUM('OFF','SCAFFOLD_ONLY','FULL') NOT NULL DEFAULT 'OFF',
        ADD policy_version INT UNSIGNED NOT NULL DEFAULT 0
    """)
    op.execute("""
        ALTER TABLE users ADD weekly_hours SMALLINT UNSIGNED NOT NULL DEFAULT 8,
        ADD skills JSON, ADD profile_version INT UNSIGNED NOT NULL DEFAULT 0
    """)
    op.execute("""
        CREATE TABLE leadership_transfers (
            id BIGINT PRIMARY KEY AUTO_INCREMENT, project_id BIGINT NOT NULL,
            previous_id BIGINT, target_id BIGINT NOT NULL, actor_id BIGINT NOT NULL,
            status ENUM('PENDING','ACCEPTED','CANCELLED','EMERGENCY') NOT NULL,
            reason VARCHAR(300), created_at DATETIME(6) NOT NULL, decided_at DATETIME(6),
            pending_slot BIGINT GENERATED ALWAYS AS
                (IF(status='PENDING',project_id,NULL)) STORED UNIQUE,
            FOREIGN KEY(project_id,previous_id) REFERENCES project_members(project_id,user_id),
            FOREIGN KEY(project_id,target_id) REFERENCES project_members(project_id,user_id),
            FOREIGN KEY(actor_id) REFERENCES users(id)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)
    op.execute("""
        CREATE TABLE team_events (
            id BIGINT PRIMARY KEY AUTO_INCREMENT, actor_id BIGINT NOT NULL,
            course_id BIGINT, project_id BIGINT, action VARCHAR(48) NOT NULL,
            detail JSON NOT NULL, created_at DATETIME(6) NOT NULL,
            FOREIGN KEY(project_id) REFERENCES projects(id),
            FOREIGN KEY(course_id) REFERENCES courses(id), FOREIGN KEY(actor_id) REFERENCES users(id),
            INDEX(project_id,id)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)
    op.execute("""
        CREATE TABLE team_receipts (
            actor_id BIGINT NOT NULL, operation VARCHAR(80) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
            request_key VARCHAR(128) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
            body_hash BINARY(32) NOT NULL, result JSON NOT NULL,
            PRIMARY KEY(actor_id,operation,request_key), FOREIGN KEY(actor_id) REFERENCES users(id)
        ) ENGINE=InnoDB
    """)
    op.execute("""
        ALTER TABLE tasks ADD start_sha CHAR(40), ADD start_binding INT UNSIGNED,
        ADD CONSTRAINT fk_start_binding FOREIGN KEY(project_id,start_binding)
            REFERENCES repository_bindings(project_id,version)
    """)


def downgrade():
    op.execute("ALTER TABLE tasks DROP FOREIGN KEY fk_start_binding, DROP start_sha, DROP start_binding")
    for table in ("team_receipts", "team_events", "leadership_transfers"):
        op.drop_table(table)
    op.execute("ALTER TABLE users DROP weekly_hours, DROP skills, DROP profile_version")
    op.execute("ALTER TABLE courses DROP policy, DROP policy_version")
