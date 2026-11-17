"""Store checked explanation rewrites so a writer model is asked once per view."""

import sqlalchemy as sa
from alembic import op

revision = "0010_explanation_cache"
down_revision = "0009_skill_kinds"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "market_explanation_cache",
        sa.Column("cache_key", sa.String(64), primary_key=True),
        sa.Column(
            "batch_id",
            sa.String(64),
            sa.ForeignKey("market_extraction_batches.batch_id"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("explanation", sa.JSON(), nullable=False),
    )
    op.create_index(
        "ix_market_explanation_cache_batch_id", "market_explanation_cache", ["batch_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_market_explanation_cache_batch_id", table_name="market_explanation_cache")
    op.drop_table("market_explanation_cache")
