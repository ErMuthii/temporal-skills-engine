"""Store computed reports for immutable completed market batches."""

import sqlalchemy as sa
from alembic import op

revision = "0008_market_trend_cache"
down_revision = "0007_market_filter_indexes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "market_trend_cache",
        sa.Column("cache_key", sa.String(64), primary_key=True),
        sa.Column(
            "batch_id",
            sa.String(64),
            sa.ForeignKey("market_extraction_batches.batch_id"),
            nullable=False,
        ),
        sa.Column("report", sa.JSON(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("market_trend_cache")
