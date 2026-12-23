"""课程与立项基础，MySQL 8.4。"""
from alembic import op

revision = "0001_foundation"
down_revision = None


def upgrade():
    op.execute("""
        CREATE TABLE users (
            id BIGINT PRIMARY KEY AUTO_INCREMENT,
            username VARCHAR(80) COLLATE utf8mb4_bin NOT NULL UNIQUE,
            display_name VARCHAR(80) NOT NULL,
            password_hash VARCHAR(255) NOT NULL,
            role ENUM('STUDENT','TEACHER','ADMIN') NOT NULL,
            active BOOLEAN NOT NULL DEFAULT TRUE,
            demo BOOLEAN NOT NULL DEFAULT FALSE
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)
    op.execute("""
        CREATE TABLE browser_sessions (
            token_hash BINARY(32) PRIMARY KEY,
            user_id BIGINT NOT NULL,
            expires_at DATETIME(6) NOT NULL,
            FOREIGN KEY (user_id) REFERENCES users(id),
            INDEX (expires_at)
        ) ENGINE=InnoDB
    """)
    op.execute("""
        CREATE TABLE courses (
            id BIGINT PRIMARY KEY AUTO_INCREMENT,
            name VARCHAR(160) NOT NULL,
            term VARCHAR(40) NOT NULL,
            teacher_id BIGINT NOT NULL,
            timezone VARCHAR(64) NOT NULL DEFAULT 'Asia/Shanghai',
            active BOOLEAN NOT NULL DEFAULT TRUE,
            FOREIGN KEY (teacher_id) REFERENCES users(id)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)
    op.execute("""
        CREATE TABLE course_enrollments (
            course_id BIGINT NOT NULL,
            user_id BIGINT NOT NULL,
            active BOOLEAN NOT NULL DEFAULT TRUE,
            can_create BOOLEAN NOT NULL DEFAULT FALSE,
            version INT UNSIGNED NOT NULL DEFAULT 1,
            PRIMARY KEY(course_id,user_id),
            FOREIGN KEY (course_id) REFERENCES courses(id),
            FOREIGN KEY (user_id) REFERENCES users(id),
            INDEX (user_id,active,course_id)
        ) ENGINE=InnoDB
    """)
    op.execute("""
        CREATE TABLE projects (
            id BIGINT PRIMARY KEY AUTO_INCREMENT,
            course_id BIGINT NOT NULL,
            title VARCHAR(160) NOT NULL,
            initial_requirement TEXT NOT NULL,
            stage ENUM('REQUIREMENT','DESIGN_PLANNING','DEVELOPMENT','QA_ACCEPTANCE','ARCHIVED')
                NOT NULL DEFAULT 'REQUIREMENT',
            stage_version INT UNSIGNED NOT NULL DEFAULT 1,
            created_at DATETIME(6) NOT NULL,
            FOREIGN KEY (course_id) REFERENCES courses(id),
            INDEX (course_id,created_at,id),
            CHECK (CHAR_LENGTH(TRIM(title)) > 0 AND CHAR_LENGTH(initial_requirement) <= 12000)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)
    op.execute("""
        CREATE TABLE project_members (
            project_id BIGINT NOT NULL,
            user_id BIGINT NOT NULL,
            role ENUM('LEADER','MEMBER') NOT NULL,
            active BOOLEAN NOT NULL DEFAULT TRUE,
            version INT UNSIGNED NOT NULL DEFAULT 1,
            leader_slot BIGINT GENERATED ALWAYS AS
                (IF(active AND role='LEADER',project_id,NULL)) STORED UNIQUE,
            PRIMARY KEY (project_id,user_id),
            FOREIGN KEY (project_id) REFERENCES projects(id),
            FOREIGN KEY (user_id) REFERENCES users(id),
            INDEX (user_id,active,project_id)
        ) ENGINE=InnoDB
    """)
    op.execute("""
        CREATE TABLE collaboration_logs (
            id BIGINT PRIMARY KEY AUTO_INCREMENT,
            project_id BIGINT NOT NULL,
            actor_type ENUM('USER','SYSTEM','AGENT') NOT NULL,
            actor_id BIGINT NOT NULL,
            action VARCHAR(64) NOT NULL,
            after_version INT UNSIGNED NOT NULL,
            created_at DATETIME(6) NOT NULL,
            FOREIGN KEY (project_id) REFERENCES projects(id),
            INDEX (project_id,created_at,id)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)
    op.execute("""
        CREATE TABLE command_receipts (
            course_id BIGINT NOT NULL,
            actor_id BIGINT NOT NULL,
            action VARCHAR(48) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
            request_key VARCHAR(128) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
            body_hash BINARY(32) NOT NULL,
            project_id BIGINT NOT NULL,
            PRIMARY KEY(course_id,actor_id,action,request_key),
            FOREIGN KEY (course_id) REFERENCES courses(id),
            FOREIGN KEY (actor_id) REFERENCES users(id),
            FOREIGN KEY (project_id) REFERENCES projects(id)
        ) ENGINE=InnoDB
    """)


def downgrade():
    for table in ("command_receipts", "collaboration_logs", "project_members", "projects",
                  "course_enrollments", "courses", "browser_sessions", "users"):
        op.drop_table(table)
