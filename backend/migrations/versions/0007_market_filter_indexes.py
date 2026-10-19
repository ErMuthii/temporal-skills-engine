"""Index the common pathway and source-evidence filters."""

from alembic import op

revision = "0007_market_filter_indexes"
down_revision = "0006_candidate_decisions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "ix_market_postings_corpus_role_period",
        "market_postings",
        ["corpus_id", "role_family", "period"],
    )
    op.create_index(
        "ix_market_skill_evidence_batch_skill_posting_start",
        "market_skill_evidence",
        ["batch_id", "skill_id", "posting_key", "start_char"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_market_skill_evidence_batch_skill_posting_start",
        table_name="market_skill_evidence",
    )
    op.drop_index(
        "ix_market_postings_corpus_role_period", table_name="market_postings"
    )
