"""Pooled skill co-occurrence per pathway: distinct postings naming both skills.

Derived from market_posting_skill_sets for a completed batch. Pairs are stored once with
skill_a < skill_b; pairs seen in fewer than three postings are not stored.
"""

import sqlalchemy as sa
from alembic import op

revision = "0013_skill_pairs"
down_revision = "0012_posting_skill_sets"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "market_skill_pairs",
        sa.Column(
            "batch_id",
            sa.String(64),
            sa.ForeignKey("market_extraction_batches.batch_id"),
            primary_key=True,
        ),
        sa.Column("role_family", sa.String(100), primary_key=True),
        sa.Column("skill_a", sa.String(100), primary_key=True),
        sa.Column("skill_b", sa.String(100), primary_key=True),
        sa.Column("postings", sa.Integer(), nullable=False),
        sa.CheckConstraint("skill_a < skill_b", name="ck_market_skill_pairs_order"),
    )
    op.create_table(
        "market_skill_pair_builds",
        sa.Column(
            "batch_id",
            sa.String(64),
            sa.ForeignKey("market_extraction_batches.batch_id"),
            primary_key=True,
        ),
        sa.Column("pair_count", sa.Integer(), nullable=False),
        sa.Column("minimum_postings", sa.Integer(), nullable=False),
        sa.Column("built_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("market_skill_pair_builds")
    op.drop_table("market_skill_pairs")
