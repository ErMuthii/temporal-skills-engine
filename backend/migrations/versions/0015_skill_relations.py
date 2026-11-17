"""Wikidata-linked skills and the broader-skill relations derived from them (ADR 0003).

skill_relation_builds records one versioned link set: the taxonomy version it describes, the
pinned Wikidata snapshot, and the reviewed class and override files. skill_entities records
each skill's link outcome, linked or not; skill_relations holds narrower-to-broader edges
between skills of the same taxonomy version. The edges are a derived knowledge-graph
projection in PostgreSQL, not a graph database.
"""

import sqlalchemy as sa
from alembic import op

revision = "0015_skill_relations"
down_revision = "0014_posting_roles"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "skill_relation_builds",
        sa.Column("relation_version", sa.String(64), primary_key=True),
        sa.Column("taxonomy_version", sa.String(40), nullable=False),
        sa.Column("snapshot_id", sa.String(64), nullable=False),
        sa.Column("retrieved_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("classes_sha256", sa.String(64), nullable=False),
        sa.Column("overrides_sha256", sa.String(64), nullable=False),
        sa.Column("linker_version", sa.String(40), nullable=False),
        sa.Column("counts", sa.JSON(), nullable=False),
        sa.Column("built_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_skill_relation_builds_taxonomy", "skill_relation_builds",
                    ["taxonomy_version", "built_at"])
    op.create_table(
        "skill_entities",
        sa.Column("relation_version", sa.String(64),
                  sa.ForeignKey("skill_relation_builds.relation_version"), primary_key=True),
        sa.Column("skill_id", sa.String(100), primary_key=True),
        sa.Column("taxonomy_version", sa.String(40), nullable=False),
        sa.Column("qid", sa.String(20), nullable=True),
        sa.Column("wikidata_label", sa.String(300), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("basis", sa.String(80), nullable=True),
        sa.Column("kind_hint", sa.String(20), nullable=True),
        sa.Column("type_qids", sa.JSON(), nullable=False),
        sa.Column("candidates", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(["taxonomy_version", "skill_id"],
                                ["skills.taxonomy_version", "skills.skill_id"]),
    )
    op.create_table(
        "skill_relations",
        sa.Column("relation_version", sa.String(64),
                  sa.ForeignKey("skill_relation_builds.relation_version"), primary_key=True),
        sa.Column("source_skill_id", sa.String(100), primary_key=True),
        sa.Column("relation", sa.String(20), primary_key=True),
        sa.Column("target_skill_id", sa.String(100), primary_key=True),
        sa.Column("taxonomy_version", sa.String(40), nullable=False),
        sa.Column("hops", sa.Integer(), nullable=False),
        sa.Column("basis", sa.String(20), nullable=False),
        sa.Column("via", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(["taxonomy_version", "source_skill_id"],
                                ["skills.taxonomy_version", "skills.skill_id"]),
        sa.ForeignKeyConstraint(["taxonomy_version", "target_skill_id"],
                                ["skills.taxonomy_version", "skills.skill_id"]),
        sa.CheckConstraint("relation IN ('broader')", name="ck_skill_relations_relation"),
        sa.CheckConstraint("source_skill_id <> target_skill_id",
                           name="ck_skill_relations_not_self"),
    )


def downgrade() -> None:
    op.drop_table("skill_relations")
    op.drop_table("skill_entities")
    op.drop_index("ix_skill_relation_builds_taxonomy", table_name="skill_relation_builds")
    op.drop_table("skill_relation_builds")
