"""A pathway classifier per batch: logistic-regression weights and held-out metrics.

market_pathway_models stores, for one batch and model version, the pathways, the skill features,
the coefficient matrix and intercepts of the classifier trained on the co-occurrence training
split, with its held-out metrics. Requests score students from these numbers directly. Derived and
rebuildable from the batch's skill sets; nothing here is a source record.
"""

import sqlalchemy as sa
from alembic import op

revision = "0017_pathway_models"
down_revision = "0016_skill_usage_clusters"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "market_pathway_models",
        sa.Column("batch_id", sa.String(64),
                  sa.ForeignKey("market_extraction_batches.batch_id"), primary_key=True),
        sa.Column("model_version", sa.String(40), primary_key=True),
        sa.Column("families", sa.JSON(), nullable=False),
        sa.Column("features", sa.JSON(), nullable=False),
        sa.Column("coefficients", sa.JSON(), nullable=False),
        sa.Column("intercepts", sa.JSON(), nullable=False),
        sa.Column("train_postings", sa.Integer(), nullable=False),
        sa.Column("test_postings", sa.Integer(), nullable=False),
        sa.Column("metrics", sa.JSON(), nullable=False),
        sa.Column("params", sa.JSON(), nullable=False),
        sa.Column("trained_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("market_pathway_models")
