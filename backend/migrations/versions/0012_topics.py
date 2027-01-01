"""课程选题按版本追加。存量项目不补造来源。"""
from alembic import op

revision = "0012_topics"
down_revision = "0011_revisions"


def upgrade():
    op.execute("ALTER TABLE projects ADD UNIQUE KEY uq_project_course(course_id,id)")
    fields = """
        course_id BIGINT NOT NULL, id CHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
        version INT UNSIGNED NOT NULL, title VARCHAR(160) NOT NULL, requirements TEXT NOT NULL,
        deadline DATETIME(6) NOT NULL, criteria JSON NOT NULL, author_id BIGINT NOT NULL,
        created_at DATETIME(6) NOT NULL,
        PRIMARY KEY(course_id,id,version), FOREIGN KEY(course_id) REFERENCES courses(id),
        FOREIGN KEY(author_id) REFERENCES users(id),
        CHECK (JSON_TYPE(criteria)='ARRAY' AND JSON_LENGTH(criteria) BETWEEN 1 AND 32)
    """
    op.execute(f"CREATE TABLE course_topics ({fields}) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4")
    op.execute(f"""
        CREATE TABLE topic_proposals (
            {fields},
            status ENUM('PENDING','RETURNED','APPROVED') NOT NULL DEFAULT 'PENDING',
            reviewer BIGINT, feedback VARCHAR(1000), decided_at DATETIME(6),
            pending BIGINT GENERATED ALWAYS AS (IF(status='PENDING',author_id,NULL)) STORED,
            UNIQUE(course_id,pending), FOREIGN KEY(reviewer) REFERENCES users(id),
            CHECK ((status='PENDING' AND reviewer IS NULL AND decided_at IS NULL)
                OR (status<>'PENDING' AND reviewer IS NOT NULL AND decided_at IS NOT NULL)),
            CHECK (status<>'RETURNED' OR (feedback IS NOT NULL AND CHAR_LENGTH(TRIM(feedback))>0))
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)
    op.execute("""
        CREATE TABLE project_origins (
            project_id BIGINT PRIMARY KEY, course_id BIGINT NOT NULL, leader_id BIGINT NOT NULL,
            topic_id CHAR(32) CHARACTER SET ascii COLLATE ascii_bin,
            proposal_id CHAR(32) CHARACTER SET ascii COLLATE ascii_bin,
            version INT UNSIGNED NOT NULL, snapshot JSON NOT NULL,
            CHECK ((topic_id IS NULL) <> (proposal_id IS NULL)),
            UNIQUE(course_id,topic_id,leader_id), UNIQUE(course_id,proposal_id),
            FOREIGN KEY(course_id,project_id) REFERENCES projects(course_id,id),
            FOREIGN KEY(project_id,leader_id) REFERENCES project_members(project_id,user_id),
            FOREIGN KEY(course_id,topic_id,version) REFERENCES course_topics(course_id,id,version),
            FOREIGN KEY(course_id,proposal_id,version) REFERENCES topic_proposals(course_id,id,version)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)


def downgrade():
    op.drop_table("project_origins")
    op.drop_table("topic_proposals")
    op.drop_table("course_topics")
    op.execute("ALTER TABLE projects DROP INDEX uq_project_course")
