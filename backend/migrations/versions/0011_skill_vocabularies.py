"""Keep each extraction vocabulary as the exact document it was hashed from.

The skills table has no case rules or term order, so it cannot reproduce a batch's
taxonomy hash. Matching new text (a CV) against a batch needs the identical vocabulary.
"""

import sqlalchemy as sa
from alembic import op

revision = "0011_skill_vocabularies"
down_revision = "0010_explanation_cache"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "skill_vocabularies",
        sa.Column("taxonomy_version", sa.String(40), primary_key=True),
        sa.Column("taxonomy_sha256", sa.String(64), nullable=False),
        sa.Column("document", sa.JSON(), nullable=False),
        sa.Column("registered_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("skill_vocabularies")
