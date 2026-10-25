"""How postings use each top skill: sentence groups per batch, pathway and skill.

market_skill_usage_builds marks a completed build for one batch and method version, with the
pinned sentence model and parameters. market_skill_usage holds, for each pathway ('all' for
every pathway) and top skill, the groups found in a sample of the sentences naming it.
Derived and rebuildable; nothing here is a source record.
"""

import sqlalchemy as sa
from alembic import op

revision = "0016_skill_usage_clusters"
down_revision = "0015_skill_relations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "market_skill_usage_builds",
        sa.Column("batch_id", sa.String(64),
                  sa.ForeignKey("market_extraction_batches.batch_id"), primary_key=True),
        sa.Column("usage_version", sa.String(40), primary_key=True),
        sa.Column("model_id", sa.String(200), nullable=False),
        sa.Column("model_revision", sa.String(64), nullable=False),
        sa.Column("params", sa.JSON(), nullable=False),
        sa.Column("skill_rows", sa.Integer(), nullable=False),
        sa.Column("built_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "market_skill_usage",
        sa.Column("batch_id", sa.String(64),
                  sa.ForeignKey("market_extraction_batches.batch_id"), primary_key=True),
        sa.Column("usage_version", sa.String(40), primary_key=True),
        sa.Column("role_family", sa.String(40), primary_key=True),
        sa.Column("skill_id", sa.String(100), primary_key=True),
        sa.Column("state", sa.String(20), nullable=False),
        sa.Column("mentions_available", sa.Integer(), nullable=False),
        sa.Column("sentences_used", sa.Integer(), nullable=False),
        sa.Column("k", sa.Integer(), nullable=False),
        sa.Column("silhouette", sa.Float(), nullable=True),
        sa.Column("clusters", sa.JSON(), nullable=False),
        sa.CheckConstraint("state IN ('clustered', 'single', 'too_few')",
                           name="ck_market_skill_usage_state"),
    )


def downgrade() -> None:
    op.drop_table("market_skill_usage")
    op.drop_table("market_skill_usage_builds")
