"""Store the chosen pathway and declared skills without storing credentials."""

import sqlalchemy as sa
from alembic import op

revision = "0004_user_preferences"
down_revision = "0003_global_market"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "user_preferences",
        sa.Column("clerk_user_id", sa.String(100), primary_key=True),
        sa.Column("role_family", sa.String(100), nullable=False),
        sa.Column("known_skill_ids", sa.JSON(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("user_preferences")
