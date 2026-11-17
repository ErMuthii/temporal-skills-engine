"""Keep an append-only audit trail of global vocabulary curation decisions."""

import sqlalchemy as sa
from alembic import op

revision = "0006_candidate_decisions"
down_revision = "0005_optional_user_focus"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "market_candidate_decisions",
        sa.Column("decision_id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("discovery_id", sa.String(64), nullable=False),
        sa.Column("candidate_id", sa.String(100), nullable=False),
        sa.Column("candidate_sha256", sa.String(64), nullable=False),
        sa.Column("decision", sa.String(20), nullable=False),
        sa.Column("target_skill_id", sa.String(100)),
        sa.Column("approved_name", sa.String(200)),
        sa.Column("note", sa.Text(), nullable=False),
        sa.Column("reviewer_user_id", sa.String(100), nullable=False),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("decision IN ('approve_new', 'merge_alias', 'reject')"),
    )
    op.create_index(
        "ix_market_candidate_decisions_discovery_id",
        "market_candidate_decisions",
        ["discovery_id"],
    )
    op.create_index(
        "ix_market_candidate_decisions_candidate_id",
        "market_candidate_decisions",
        ["candidate_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_market_candidate_decisions_candidate_id", table_name="market_candidate_decisions"
    )
    op.drop_index(
        "ix_market_candidate_decisions_discovery_id", table_name="market_candidate_decisions"
    )
    op.drop_table("market_candidate_decisions")
