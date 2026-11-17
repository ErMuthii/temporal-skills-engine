"""Specific roles under the six families, kept apart from the frozen corpus (ADR 0002, D).

market_posting_roles records one versioned role (or none) per posting, with the seniority
wording found in its title. market_role_profiles holds per-role, per-month skill counts
derived from a batch's posting skill sets. Students may save a target role.
"""

import sqlalchemy as sa
from alembic import op

revision = "0014_posting_roles"
down_revision = "0013_skill_pairs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "market_role_versions",
        sa.Column("role_version", sa.String(64), primary_key=True),
        sa.Column("corpus_id", sa.String(64), sa.ForeignKey("market_corpora.corpus_id"),
                  primary_key=True),
        sa.Column("definition", sa.JSON(), nullable=False),
        sa.Column("summary", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "market_posting_roles",
        sa.Column("corpus_id", sa.String(64), primary_key=True),
        sa.Column("posting_key", sa.String(64), primary_key=True),
        sa.Column("role_version", sa.String(64), primary_key=True),
        sa.Column("role_id", sa.String(100), nullable=True),
        sa.Column("seniority", sa.String(20), nullable=False),
        sa.Column("method", sa.String(20), nullable=False),
        sa.Column("score", sa.Float(), nullable=True),
        sa.ForeignKeyConstraint(
            ["corpus_id", "posting_key"],
            ["market_postings.corpus_id", "market_postings.posting_key"],
        ),
        sa.CheckConstraint("method IN ('rule', 'jobbert', 'family')",
                           name="ck_market_posting_roles_method"),
    )
    op.create_index(
        "ix_market_posting_roles_version_role",
        "market_posting_roles",
        ["role_version", "role_id"],
    )
    op.create_table(
        "market_role_profiles",
        sa.Column("batch_id", sa.String(64),
                  sa.ForeignKey("market_extraction_batches.batch_id"), primary_key=True),
        sa.Column("role_version", sa.String(64), primary_key=True),
        sa.Column("role_id", sa.String(100), primary_key=True),
        sa.Column("period", sa.Date(), primary_key=True),
        sa.Column("total_postings", sa.Integer(), nullable=False),
        sa.Column("postings_with_skills", sa.Integer(), nullable=False),
        sa.Column("skill_counts", sa.JSON(), nullable=False),
    )
    op.add_column("user_preferences", sa.Column("target_role", sa.String(100), nullable=True))


def downgrade() -> None:
    op.drop_column("user_preferences", "target_role")
    op.drop_table("market_role_profiles")
    op.drop_index("ix_market_posting_roles_version_role", table_name="market_posting_roles")
    op.drop_table("market_posting_roles")
    op.drop_table("market_role_versions")
