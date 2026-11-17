"""Create the source, vacancy, taxonomy and extraction history tables."""

import sqlalchemy as sa
from alembic import op

revision = "0001_extraction"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "source_records",
        sa.Column("message_key", sa.String(64), primary_key=True),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("message_index", sa.Integer(), nullable=False),
        sa.Column("observed_at", sa.String(64)),
        sa.Column("partition", sa.String(20), nullable=False),
        sa.CheckConstraint("partition IN ('development', 'train_pool')"),
    )
    op.create_table(
        "vacancies",
        sa.Column("vacancy_key", sa.String(64), primary_key=True),
        sa.Column(
            "source_message_key",
            sa.String(64),
            sa.ForeignKey("source_records.message_key"),
            nullable=False,
        ),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("description_text", sa.Text(), nullable=False),
        sa.Column("source_text_hash", sa.String(64), nullable=False),
        sa.Column("partition", sa.String(20), nullable=False),
        sa.Column("tech_relevance", sa.String(10), nullable=False),
        sa.Column("exact_duplicate_of", sa.String(64)),
        sa.Column("canonical", sa.JSON(), nullable=False),
        sa.Column("dataset_sha256", sa.String(64), nullable=False),
        sa.CheckConstraint("partition IN ('development', 'train_pool')"),
    )
    op.create_index("ix_vacancies_partition", "vacancies", ["partition"])
    op.create_index("ix_vacancies_tech_relevance", "vacancies", ["tech_relevance"])
    op.create_table(
        "skills",
        sa.Column("taxonomy_version", sa.String(40), primary_key=True),
        sa.Column("skill_id", sa.String(100), primary_key=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("category", sa.String(100), nullable=False),
        sa.Column("aliases", sa.JSON(), nullable=False),
    )
    op.create_table(
        "extraction_runs",
        sa.Column("run_id", sa.String(36), primary_key=True),
        sa.Column(
            "vacancy_key", sa.String(64), sa.ForeignKey("vacancies.vacancy_key"), nullable=False
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("method", sa.String(20), nullable=False),
        sa.Column("source_text_hash", sa.String(64), nullable=False),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.CheckConstraint("method IN ('dictionary', 'gliner', 'hybrid')"),
    )
    op.create_index("ix_extraction_runs_vacancy_key", "extraction_runs", ["vacancy_key"])
    op.create_table(
        "extracted_skill_mentions",
        sa.Column("mention_id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("run_id", sa.String(36), sa.ForeignKey("extraction_runs.run_id"), nullable=False),
        sa.Column("start_char", sa.Integer(), nullable=False),
        sa.Column("end_char", sa.Integer(), nullable=False),
        sa.Column("surface", sa.Text(), nullable=False),
        sa.Column("skill_id", sa.String(100)),
        sa.Column("model_score", sa.Float()),
        sa.Column("prediction", sa.JSON(), nullable=False),
        sa.CheckConstraint("start_char >= 0 AND end_char > start_char"),
    )
    op.create_index("ix_extracted_skill_mentions_run_id", "extracted_skill_mentions", ["run_id"])


def downgrade() -> None:
    for table in (
        "extracted_skill_mentions",
        "extraction_runs",
        "skills",
        "vacancies",
        "source_records",
    ):
        op.drop_table(table)
