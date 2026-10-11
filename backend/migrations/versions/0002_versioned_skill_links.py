"""Enforce normalized mention mappings to the versioned skill vocabulary."""

import sqlalchemy as sa
from alembic import op

revision = "0002_skill_links"
down_revision = "0001_extraction"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("extracted_skill_mentions", sa.Column("taxonomy_version", sa.String(40)))
    op.execute("""
        UPDATE extracted_skill_mentions AS mentions
        SET taxonomy_version = runs.metadata_json->>'taxonomy_version'
        FROM extraction_runs AS runs WHERE mentions.run_id = runs.run_id
    """)
    op.alter_column("extracted_skill_mentions", "taxonomy_version", nullable=False)
    op.create_foreign_key(
        "fk_mention_versioned_skill",
        "extracted_skill_mentions",
        "skills",
        ["taxonomy_version", "skill_id"],
        ["taxonomy_version", "skill_id"],
    )


def downgrade() -> None:
    op.drop_constraint("fk_mention_versioned_skill", "extracted_skill_mentions", type_="foreignkey")
    op.drop_column("extracted_skill_mentions", "taxonomy_version")
