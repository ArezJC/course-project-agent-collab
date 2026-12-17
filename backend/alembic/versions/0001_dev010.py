"""Initial schema for DEV-010."""

from alembic import op
from app.schema_v1 import metadata

revision = "0001_dev010"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    for table in metadata.sorted_tables:
        table.create(op.get_bind(), checkfirst=False)


def downgrade() -> None:
    raise RuntimeError("Initial migration is destructive to reverse; restore a verified backup instead.")
