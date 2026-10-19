"""Allow users to explore and save known skills without choosing a pathway."""

import sqlalchemy as sa
from alembic import op

revision = "0005_optional_user_focus"
down_revision = "0004_user_preferences"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column(
        "user_preferences",
        "role_family",
        existing_type=sa.String(100),
        nullable=True,
    )


def downgrade() -> None:
    op.execute(
        "UPDATE user_preferences SET role_family = 'software_engineering' "
        "WHERE role_family IS NULL"
    )
    op.alter_column(
        "user_preferences",
        "role_family",
        existing_type=sa.String(100),
        nullable=False,
    )
