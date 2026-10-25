"""Application records: verified sources and unverified, versioned predictions."""

from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from skillgap.database.base import Base


class SourceRecord(Base):
    __tablename__ = "source_records"
    message_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    content_hash: Mapped[str] = mapped_column(String(64))
    message_index: Mapped[int] = mapped_column(Integer)
    observed_at: Mapped[str | None] = mapped_column(String(64))
    partition: Mapped[str] = mapped_column(String(20))
    __table_args__ = (CheckConstraint("partition IN ('development', 'train_pool')"),)


class Vacancy(Base):
    __tablename__ = "vacancies"
    vacancy_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    source_message_key: Mapped[str] = mapped_column(ForeignKey("source_records.message_key"))
    title: Mapped[str] = mapped_column(Text)
    description_text: Mapped[str] = mapped_column(Text)
    source_text_hash: Mapped[str] = mapped_column(String(64))
    partition: Mapped[str] = mapped_column(String(20), index=True)
    tech_relevance: Mapped[str] = mapped_column(String(10), index=True)
    exact_duplicate_of: Mapped[str | None] = mapped_column(String(64))
    canonical: Mapped[dict[str, Any]] = mapped_column(JSON)
    dataset_sha256: Mapped[str] = mapped_column(String(64))
    __table_args__ = (CheckConstraint("partition IN ('development', 'train_pool')"),)


class Skill(Base):
    __tablename__ = "skills"
    taxonomy_version: Mapped[str] = mapped_column(String(40), primary_key=True)
    skill_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    category: Mapped[str] = mapped_column(String(100))
    kind: Mapped[str | None] = mapped_column(String(20))
    aliases: Mapped[list[str]] = mapped_column(JSON)
    __table_args__ = (
        CheckConstraint(
            "kind IS NULL OR kind IN ('language', 'framework', 'tool', 'skill', 'concept', "
            "'methodology', 'certification')",
            name="ck_skills_kind",
        ),
    )


class ExtractionRun(Base):
    __tablename__ = "extraction_runs"
    run_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    vacancy_key: Mapped[str] = mapped_column(ForeignKey("vacancies.vacancy_key"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    method: Mapped[str] = mapped_column(String(20))
    source_text_hash: Mapped[str] = mapped_column(String(64))
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    __table_args__ = (CheckConstraint("method IN ('dictionary', 'gliner', 'hybrid')"),)


class SkillMention(Base):
    __tablename__ = "extracted_skill_mentions"
    mention_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("extraction_runs.run_id"), index=True)
    start_char: Mapped[int] = mapped_column(Integer)
    end_char: Mapped[int] = mapped_column(Integer)
    surface: Mapped[str] = mapped_column(Text)
    skill_id: Mapped[str | None] = mapped_column(String(100))
    taxonomy_version: Mapped[str] = mapped_column(String(40))
    model_score: Mapped[float | None] = mapped_column(Float)
    prediction: Mapped[dict[str, Any]] = mapped_column(JSON)
    __table_args__ = (
        CheckConstraint("start_char >= 0 AND end_char > start_char"),
        ForeignKeyConstraint(
            ["taxonomy_version", "skill_id"],
            ["skills.taxonomy_version", "skills.skill_id"],
            name="fk_mention_versioned_skill",
        ),
    )


class MarketCorpus(Base):
    __tablename__ = "market_corpora"
    corpus_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    posting_count: Mapped[int] = mapped_column(Integer)
    manifest: Mapped[dict[str, Any]] = mapped_column(JSON)


class MarketCandidateDecision(Base):
    """Append-only administrator decisions on a frozen candidate discovery run."""

    __tablename__ = "market_candidate_decisions"
    decision_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    discovery_id: Mapped[str] = mapped_column(String(64), index=True)
    candidate_id: Mapped[str] = mapped_column(String(100), index=True)
    candidate_sha256: Mapped[str] = mapped_column(String(64))
    decision: Mapped[str] = mapped_column(String(20))
    target_skill_id: Mapped[str | None] = mapped_column(String(100))
    approved_name: Mapped[str | None] = mapped_column(String(200))
    note: Mapped[str] = mapped_column(Text)
    reviewer_user_id: Mapped[str] = mapped_column(String(100))
    reviewed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # Set for new skills from local-skills/v5 on; earlier decisions take kinds from a file.
    kind: Mapped[str | None] = mapped_column(String(20), default=None)
    category: Mapped[str | None] = mapped_column(String(100), default=None)
    match_case: Mapped[bool] = mapped_column(Boolean, default=False)
    __table_args__ = (
        CheckConstraint("decision IN ('approve_new', 'merge_alias', 'reject')"),
    )


class MarketPosting(Base):
    __tablename__ = "market_postings"
    corpus_id: Mapped[str] = mapped_column(ForeignKey("market_corpora.corpus_id"), primary_key=True)
    posting_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    source: Mapped[str] = mapped_column(String(100))
    source_job_id: Mapped[str] = mapped_column(Text)
    source_url: Mapped[str] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text)
    company: Mapped[str] = mapped_column(Text)
    description_text: Mapped[str] = mapped_column(Text)
    text_sha256: Mapped[str] = mapped_column(String(64))
    posted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    period: Mapped[date] = mapped_column(Date, index=True)
    observed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    country: Mapped[str | None] = mapped_column(String(100), index=True)
    role_family: Mapped[str] = mapped_column(String(100), index=True)
    provenance: Mapped[dict[str, Any]] = mapped_column(JSON)
    __table_args__ = (
        UniqueConstraint("corpus_id", "source", "source_job_id"),
        Index("ix_market_postings_corpus_role_period", "corpus_id", "role_family", "period"),
    )


class MarketBatch(Base):
    __tablename__ = "market_extraction_batches"
    batch_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    corpus_id: Mapped[str] = mapped_column(ForeignKey("market_corpora.corpus_id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(20))
    config: Mapped[dict[str, Any]] = mapped_column(JSON)
    __table_args__ = (CheckConstraint("status IN ('partial', 'completed')"),)


class SkillVocabulary(Base):
    """The exact vocabulary document an extraction batch hashed, keyed by its version."""

    __tablename__ = "skill_vocabularies"
    taxonomy_version: Mapped[str] = mapped_column(String(40), primary_key=True)
    taxonomy_sha256: Mapped[str] = mapped_column(String(64))
    document: Mapped[dict[str, Any]] = mapped_column(JSON)
    registered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class SkillRelationBuild(Base):
    """One versioned Wikidata link set for a taxonomy version, with its pinned sources."""

    __tablename__ = "skill_relation_builds"
    relation_version: Mapped[str] = mapped_column(String(64), primary_key=True)
    taxonomy_version: Mapped[str] = mapped_column(String(40))
    snapshot_id: Mapped[str] = mapped_column(String(64))
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    classes_sha256: Mapped[str] = mapped_column(String(64))
    overrides_sha256: Mapped[str] = mapped_column(String(64))
    linker_version: Mapped[str] = mapped_column(String(40))
    counts: Mapped[dict[str, Any]] = mapped_column(JSON)
    built_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        Index("ix_skill_relation_builds_taxonomy", "taxonomy_version", "built_at"),
    )


class SkillEntity(Base):
    """A skill's Wikidata link outcome in one link set, linked or not."""

    __tablename__ = "skill_entities"
    relation_version: Mapped[str] = mapped_column(
        String(64), ForeignKey("skill_relation_builds.relation_version"), primary_key=True
    )
    skill_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    taxonomy_version: Mapped[str] = mapped_column(String(40))
    qid: Mapped[str | None] = mapped_column(String(20))
    wikidata_label: Mapped[str | None] = mapped_column(String(300))
    description: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20))
    basis: Mapped[str | None] = mapped_column(String(80))
    kind_hint: Mapped[str | None] = mapped_column(String(20))
    type_qids: Mapped[list[str]] = mapped_column(JSON)
    candidates: Mapped[list[dict[str, Any]]] = mapped_column(JSON)
    __table_args__ = (
        ForeignKeyConstraint(
            ["taxonomy_version", "skill_id"], ["skills.taxonomy_version", "skills.skill_id"]
        ),
    )


class SkillRelation(Base):
    """A narrower-to-broader edge between two skills (a derived graph projection)."""

    __tablename__ = "skill_relations"
    relation_version: Mapped[str] = mapped_column(
        String(64), ForeignKey("skill_relation_builds.relation_version"), primary_key=True
    )
    source_skill_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    relation: Mapped[str] = mapped_column(String(20), primary_key=True)
    target_skill_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    taxonomy_version: Mapped[str] = mapped_column(String(40))
    hops: Mapped[int] = mapped_column(Integer)
    basis: Mapped[str] = mapped_column(String(20))
    via: Mapped[list[dict[str, Any]]] = mapped_column(JSON)
    __table_args__ = (
        ForeignKeyConstraint(
            ["taxonomy_version", "source_skill_id"],
            ["skills.taxonomy_version", "skills.skill_id"],
        ),
        ForeignKeyConstraint(
            ["taxonomy_version", "target_skill_id"],
            ["skills.taxonomy_version", "skills.skill_id"],
        ),
        CheckConstraint("relation IN ('broader')", name="ck_skill_relations_relation"),
        CheckConstraint(
            "source_skill_id <> target_skill_id", name="ck_skill_relations_not_self"
        ),
    )


class MarketPostingSkillSet(Base):
    """A processed posting's distinct skill IDs in one completed batch (derived, rebuildable)."""

    __tablename__ = "market_posting_skill_sets"
    batch_id: Mapped[str] = mapped_column(
        ForeignKey("market_extraction_batches.batch_id"), primary_key=True
    )
    posting_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    role_family: Mapped[str] = mapped_column(String(100))
    country: Mapped[str | None] = mapped_column(String(100))
    period: Mapped[date] = mapped_column(Date)
    skill_ids: Mapped[list[str]] = mapped_column(ARRAY(String(100)))
    __table_args__ = (
        Index("ix_market_posting_skill_sets_batch_role", "batch_id", "role_family", "country"),
    )


class MarketSkillSetBuild(Base):
    """Marks a batch whose skill sets are complete; written with them in one transaction."""

    __tablename__ = "market_skill_set_builds"
    batch_id: Mapped[str] = mapped_column(
        ForeignKey("market_extraction_batches.batch_id"), primary_key=True
    )
    posting_count: Mapped[int] = mapped_column(Integer)
    built_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class MarketSkillPair(Base):
    """Distinct postings in one pathway naming both skills (skill_a < skill_b), pooled."""

    __tablename__ = "market_skill_pairs"
    batch_id: Mapped[str] = mapped_column(
        ForeignKey("market_extraction_batches.batch_id"), primary_key=True
    )
    role_family: Mapped[str] = mapped_column(String(100), primary_key=True)
    skill_a: Mapped[str] = mapped_column(String(100), primary_key=True)
    skill_b: Mapped[str] = mapped_column(String(100), primary_key=True)
    postings: Mapped[int] = mapped_column(Integer)
    __table_args__ = (CheckConstraint("skill_a < skill_b", name="ck_market_skill_pairs_order"),)


class MarketSkillPairBuild(Base):
    """Marks a batch whose pair counts are complete for every pathway."""

    __tablename__ = "market_skill_pair_builds"
    batch_id: Mapped[str] = mapped_column(
        ForeignKey("market_extraction_batches.batch_id"), primary_key=True
    )
    pair_count: Mapped[int] = mapped_column(Integer)
    minimum_postings: Mapped[int] = mapped_column(Integer)
    built_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class MarketSkillUsageBuild(Base):
    """A completed usage-cluster build for one batch and method version (derived marker)."""

    __tablename__ = "market_skill_usage_builds"
    batch_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("market_extraction_batches.batch_id"), primary_key=True
    )
    usage_version: Mapped[str] = mapped_column(String(40), primary_key=True)
    model_id: Mapped[str] = mapped_column(String(200))
    model_revision: Mapped[str] = mapped_column(String(64))
    params: Mapped[dict[str, Any]] = mapped_column(JSON)
    skill_rows: Mapped[int] = mapped_column(Integer)
    built_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class MarketPathwayModel(Base):
    """Weights and held-out metrics of the pathway classifier for one batch (derived)."""

    __tablename__ = "market_pathway_models"
    batch_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("market_extraction_batches.batch_id"), primary_key=True
    )
    model_version: Mapped[str] = mapped_column(String(40), primary_key=True)
    families: Mapped[list[str]] = mapped_column(JSON)
    features: Mapped[list[str]] = mapped_column(JSON)
    coefficients: Mapped[list[list[float]]] = mapped_column(JSON)
    intercepts: Mapped[list[float]] = mapped_column(JSON)
    train_postings: Mapped[int] = mapped_column(Integer)
    test_postings: Mapped[int] = mapped_column(Integer)
    metrics: Mapped[dict[str, Any]] = mapped_column(JSON)
    params: Mapped[dict[str, Any]] = mapped_column(JSON)
    trained_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class MarketSkillUsage(Base):
    """Sentence groups for one top skill in one pathway of a batch (derived, rebuildable)."""

    __tablename__ = "market_skill_usage"
    batch_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("market_extraction_batches.batch_id"), primary_key=True
    )
    usage_version: Mapped[str] = mapped_column(String(40), primary_key=True)
    role_family: Mapped[str] = mapped_column(String(40), primary_key=True)
    skill_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    state: Mapped[str] = mapped_column(String(20))
    mentions_available: Mapped[int] = mapped_column(Integer)
    sentences_used: Mapped[int] = mapped_column(Integer)
    k: Mapped[int] = mapped_column(Integer)
    silhouette: Mapped[float | None] = mapped_column(Float)
    clusters: Mapped[list[dict[str, Any]]] = mapped_column(JSON)
    __table_args__ = (
        CheckConstraint(
            "state IN ('clustered', 'single', 'too_few')", name="ck_market_skill_usage_state"
        ),
    )


class MarketRoleVersion(Base):
    """One versioned set of role rules, prototypes and model, applied to one corpus."""

    __tablename__ = "market_role_versions"
    role_version: Mapped[str] = mapped_column(String(64), primary_key=True)
    corpus_id: Mapped[str] = mapped_column(
        ForeignKey("market_corpora.corpus_id"), primary_key=True
    )
    definition: Mapped[dict[str, Any]] = mapped_column(JSON)
    summary: Mapped[dict[str, Any]] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class MarketPostingRole(Base):
    """A posting's specific role in one role version; None keeps it at family level."""

    __tablename__ = "market_posting_roles"
    corpus_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    posting_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    role_version: Mapped[str] = mapped_column(String(64), primary_key=True)
    role_id: Mapped[str | None] = mapped_column(String(100))
    seniority: Mapped[str] = mapped_column(String(20))
    method: Mapped[str] = mapped_column(String(20))
    score: Mapped[float | None] = mapped_column(Float)
    __table_args__ = (
        ForeignKeyConstraint(
            ["corpus_id", "posting_key"],
            ["market_postings.corpus_id", "market_postings.posting_key"],
        ),
        CheckConstraint("method IN ('rule', 'jobbert', 'family')",
                        name="ck_market_posting_roles_method"),
        Index("ix_market_posting_roles_version_role", "role_version", "role_id"),
    )


class MarketRoleProfile(Base):
    """Per-role, per-month posting and skill counts derived from a batch's skill sets."""

    __tablename__ = "market_role_profiles"
    batch_id: Mapped[str] = mapped_column(
        ForeignKey("market_extraction_batches.batch_id"), primary_key=True
    )
    role_version: Mapped[str] = mapped_column(String(64), primary_key=True)
    role_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    period: Mapped[date] = mapped_column(Date, primary_key=True)
    total_postings: Mapped[int] = mapped_column(Integer)
    postings_with_skills: Mapped[int] = mapped_column(Integer)
    skill_counts: Mapped[dict[str, int]] = mapped_column(JSON)


class MarketTrendCache(Base):
    """Immutable-filter report for a completed extraction batch."""

    __tablename__ = "market_trend_cache"
    cache_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    batch_id: Mapped[str] = mapped_column(ForeignKey("market_extraction_batches.batch_id"))
    report: Mapped[dict[str, Any]] = mapped_column(JSON)


class MarketExplanationCache(Base):
    """Writer rewrites that passed every check, stored per batch, filters, skill and writer."""

    __tablename__ = "market_explanation_cache"
    cache_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    batch_id: Mapped[str] = mapped_column(
        ForeignKey("market_extraction_batches.batch_id"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    explanation: Mapped[dict[str, Any]] = mapped_column(JSON)


class MarketExtraction(Base):
    """A completed extraction exists even when there are zero skill mentions."""

    __tablename__ = "market_posting_extractions"
    batch_id: Mapped[str] = mapped_column(
        ForeignKey("market_extraction_batches.batch_id"), primary_key=True
    )
    posting_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    corpus_id: Mapped[str] = mapped_column(String(64))
    mention_count: Mapped[int] = mapped_column(Integer)
    result: Mapped[dict[str, Any]] = mapped_column(JSON)
    __table_args__ = (
        ForeignKeyConstraint(
            ["corpus_id", "posting_key"],
            ["market_postings.corpus_id", "market_postings.posting_key"],
        ),
    )


class MarketSkillEvidence(Base):
    __tablename__ = "market_skill_evidence"
    evidence_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    batch_id: Mapped[str] = mapped_column(String(64), index=True)
    posting_key: Mapped[str] = mapped_column(String(64))
    start_char: Mapped[int] = mapped_column(Integer)
    end_char: Mapped[int] = mapped_column(Integer)
    surface: Mapped[str] = mapped_column(Text)
    taxonomy_version: Mapped[str] = mapped_column(String(40))
    skill_id: Mapped[str | None] = mapped_column(String(100), index=True)
    model_score: Mapped[float | None] = mapped_column(Float)
    __table_args__ = (
        ForeignKeyConstraint(
            ["batch_id", "posting_key"],
            ["market_posting_extractions.batch_id", "market_posting_extractions.posting_key"],
        ),
        ForeignKeyConstraint(
            ["taxonomy_version", "skill_id"], ["skills.taxonomy_version", "skills.skill_id"]
        ),
        UniqueConstraint("batch_id", "posting_key", "start_char", "end_char"),
        CheckConstraint("start_char >= 0 AND end_char > start_char"),
        Index(
            "ix_market_skill_evidence_batch_skill_posting_start",
            "batch_id", "skill_id", "posting_key", "start_char",
        ),
    )


class UserPreference(Base):
    """Optional career focus and self-declared skills; identity remains with Clerk."""

    __tablename__ = "user_preferences"
    clerk_user_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    role_family: Mapped[str | None] = mapped_column(String(100), nullable=True)
    target_role: Mapped[str | None] = mapped_column(String(100), nullable=True)
    known_skill_ids: Mapped[list[str]] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
