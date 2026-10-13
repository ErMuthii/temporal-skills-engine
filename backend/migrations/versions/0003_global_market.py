"""Add isolated public posting corpora and resumable extraction evidence."""

import sqlalchemy as sa
from alembic import op

revision = "0003_global_market"
down_revision = "0002_skill_links"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "market_corpora",
        sa.Column("corpus_id", sa.String(64), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("posting_count", sa.Integer(), nullable=False),
        sa.Column("manifest", sa.JSON(), nullable=False),
    )
    op.create_table(
        "market_postings",
        sa.Column(
            "corpus_id", sa.String(64), sa.ForeignKey("market_corpora.corpus_id"), primary_key=True
        ),
        sa.Column("posting_key", sa.String(64), primary_key=True),
        sa.Column("source", sa.String(100), nullable=False),
        sa.Column("source_job_id", sa.Text(), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("company", sa.Text(), nullable=False),
        sa.Column("description_text", sa.Text(), nullable=False),
        sa.Column("text_sha256", sa.String(64), nullable=False),
        sa.Column("posted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("period", sa.Date(), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True)),
        sa.Column("country", sa.String(100)),
        sa.Column("role_family", sa.String(100), nullable=False),
        sa.Column("provenance", sa.JSON(), nullable=False),
        sa.UniqueConstraint("corpus_id", "source", "source_job_id"),
    )
    for field in ("period", "country", "role_family"):
        op.create_index(f"ix_market_postings_{field}", "market_postings", [field])
    op.create_table(
        "market_extraction_batches",
        sa.Column("batch_id", sa.String(64), primary_key=True),
        sa.Column(
            "corpus_id", sa.String(64), sa.ForeignKey("market_corpora.corpus_id"), nullable=False
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("config", sa.JSON(), nullable=False),
        sa.CheckConstraint("status IN ('partial', 'completed')"),
    )
    op.create_index(
        "ix_market_extraction_batches_corpus_id", "market_extraction_batches", ["corpus_id"]
    )
    op.create_table(
        "market_posting_extractions",
        sa.Column(
            "batch_id",
            sa.String(64),
            sa.ForeignKey("market_extraction_batches.batch_id"),
            primary_key=True,
        ),
        sa.Column("posting_key", sa.String(64), primary_key=True),
        sa.Column("corpus_id", sa.String(64), nullable=False),
        sa.Column("mention_count", sa.Integer(), nullable=False),
        sa.Column("result", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(
            ["corpus_id", "posting_key"],
            ["market_postings.corpus_id", "market_postings.posting_key"],
        ),
    )
    op.create_table(
        "market_skill_evidence",
        sa.Column("evidence_id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("batch_id", sa.String(64), nullable=False),
        sa.Column("posting_key", sa.String(64), nullable=False),
        sa.Column("start_char", sa.Integer(), nullable=False),
        sa.Column("end_char", sa.Integer(), nullable=False),
        sa.Column("surface", sa.Text(), nullable=False),
        sa.Column("taxonomy_version", sa.String(40), nullable=False),
        sa.Column("skill_id", sa.String(100)),
        sa.Column("model_score", sa.Float()),
        sa.ForeignKeyConstraint(
            ["batch_id", "posting_key"],
            ["market_posting_extractions.batch_id", "market_posting_extractions.posting_key"],
        ),
        sa.ForeignKeyConstraint(
            ["taxonomy_version", "skill_id"], ["skills.taxonomy_version", "skills.skill_id"]
        ),
        sa.UniqueConstraint("batch_id", "posting_key", "start_char", "end_char"),
        sa.CheckConstraint("start_char >= 0 AND end_char > start_char"),
    )
    op.create_index("ix_market_skill_evidence_batch_id", "market_skill_evidence", ["batch_id"])
    op.create_index("ix_market_skill_evidence_skill_id", "market_skill_evidence", ["skill_id"])


def downgrade() -> None:
    for name in (
        "market_skill_evidence",
        "market_posting_extractions",
        "market_extraction_batches",
        "market_postings",
        "market_corpora",
    ):
        op.drop_table(name)
