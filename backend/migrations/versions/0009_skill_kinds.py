"""Record what a learner would study (tool, concept, certification...) for each skill.

Nullable because taxonomy versions before local-skills/v5 were never classified. Candidate
decisions also carry the kind, domain and case rule a new skill should be promoted with.
"""

import sqlalchemy as sa
from alembic import op

revision = "0009_skill_kinds"
down_revision = "0008_market_trend_cache"
branch_labels = None
depends_on = None

KINDS = ("language", "framework", "tool", "skill", "concept", "methodology", "certification")


def upgrade() -> None:
    op.add_column("skills", sa.Column("kind", sa.String(20), nullable=True))
    op.create_check_constraint(
        "ck_skills_kind",
        "skills",
        "kind IS NULL OR kind IN (" + ", ".join(f"'{kind}'" for kind in KINDS) + ")",
    )
    op.add_column("market_candidate_decisions", sa.Column("kind", sa.String(20)))
    op.add_column("market_candidate_decisions", sa.Column("category", sa.String(100)))
    op.add_column(
        "market_candidate_decisions",
        sa.Column("match_case", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("market_candidate_decisions", "match_case")
    op.drop_column("market_candidate_decisions", "category")
    op.drop_column("market_candidate_decisions", "kind")
    op.drop_constraint("ck_skills_kind", "skills", type_="check")
    op.drop_column("skills", "kind")
