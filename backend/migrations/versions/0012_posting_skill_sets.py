"""One row per processed posting with its distinct skill IDs, derived from a completed batch.

A relational projection of market_skill_evidence (1.8M rows for one batch) that posting
matching and skill co-occurrence read instead of re-aggregating evidence per request.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0012_posting_skill_sets"
down_revision = "0011_skill_vocabularies"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "market_posting_skill_sets",
        sa.Column(
            "batch_id",
            sa.String(64),
            sa.ForeignKey("market_extraction_batches.batch_id"),
            primary_key=True,
        ),
        sa.Column("posting_key", sa.String(64), primary_key=True),
        sa.Column("role_family", sa.String(100), nullable=False),
        sa.Column("country", sa.String(100), nullable=True),
        sa.Column("period", sa.Date(), nullable=False),
        sa.Column("skill_ids", postgresql.ARRAY(sa.String(100)), nullable=False),
    )
    op.create_index(
        "ix_market_posting_skill_sets_batch_role",
        "market_posting_skill_sets",
        ["batch_id", "role_family", "country"],
    )
    op.create_table(
        "market_skill_set_builds",
        sa.Column(
            "batch_id",
            sa.String(64),
            sa.ForeignKey("market_extraction_batches.batch_id"),
            primary_key=True,
        ),
        sa.Column("posting_count", sa.Integer(), nullable=False),
        sa.Column("built_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("market_skill_set_builds")
    op.drop_index(
        "ix_market_posting_skill_sets_batch_role", table_name="market_posting_skill_sets"
    )
    op.drop_table("market_posting_skill_sets")
