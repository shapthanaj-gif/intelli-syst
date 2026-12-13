import uuid
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

try:
    from pgvector.sqlalchemy import Vector
except Exception:
    Vector = None


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _uuid() -> str:
    return str(uuid.uuid4())


JSONType = JSON().with_variant(JSONB, "postgresql")
from app.database.binary_embedding import SQLiteEmbeddingType

EmbeddingType = (
    JSON().with_variant(Vector(768), "postgresql")
    if Vector is not None
    else JSONType
).with_variant(SQLiteEmbeddingType(), "sqlite")


class Base(DeclarativeBase):
    pass


# 1. research_jobs
class ResearchJobRow(Base):
    __tablename__ = "research_jobs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    research_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    user_id: Mapped[str] = mapped_column(String(128), nullable=False, default="dev-local-user", index=True)
    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False, default="dev-tenant", index=True)
    input: Mapped[str] = mapped_column(Text, nullable=False)
    objective: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    research_profile: Mapped[str] = mapped_column(String(64), default="general")
    research_depth: Mapped[str] = mapped_column(String(32), default="deep")
    location_json: Mapped[Optional[dict]] = mapped_column(JSONType, nullable=True)
    constraints_json: Mapped[Optional[dict]] = mapped_column(JSONType, nullable=True)
    report_instruction_json: Mapped[Optional[dict]] = mapped_column(JSONType, nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="queued", index=True)
    current_phase: Mapped[int] = mapped_column(Integer, default=1)
    current_stage: Mapped[str] = mapped_column(String(64), default="queued")
    verification_iteration: Mapped[int] = mapped_column(Integer, default=0)
    phases_json: Mapped[Optional[dict]] = mapped_column(JSONType, nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    dispatched_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


# 2. research_topics
class ResearchTopicRow(Base):
    __tablename__ = "research_topics"
    __table_args__ = (UniqueConstraint("research_id", "topic_id", name="uq_research_topic"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    topic_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    research_id: Mapped[str] = mapped_column(ForeignKey("research_jobs.research_id", ondelete="CASCADE"), index=True)
    topic_name: Mapped[str] = mapped_column(String(256), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    scope: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    priority: Mapped[str] = mapped_column(String(16), default="high")
    coverage_status: Mapped[str] = mapped_column(String(32), default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 3. information_requirements
class InformationRequirementRow(Base):
    __tablename__ = "information_requirements"
    __table_args__ = (UniqueConstraint("research_id", "requirement_id", name="uq_research_req"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    requirement_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    research_id: Mapped[str] = mapped_column(ForeignKey("research_jobs.research_id", ondelete="CASCADE"), index=True)
    topic_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    requirement_description: Mapped[str] = mapped_column(Text, nullable=False)
    required_evidence_json: Mapped[Optional[list]] = mapped_column(JSONType, nullable=True)
    priority: Mapped[str] = mapped_column(String(16), default="high")
    coverage_status: Mapped[str] = mapped_column(String(32), default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 4. search_queries
class SearchQueryRow(Base):
    __tablename__ = "search_queries"
    __table_args__ = (UniqueConstraint("research_id", "query_id", name="uq_research_query"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    query_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    research_id: Mapped[str] = mapped_column(ForeignKey("research_jobs.research_id", ondelete="CASCADE"), index=True)
    topic_id: Mapped[str] = mapped_column(String(64), nullable=False)
    requirement_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    gap_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    origin_assessment_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    query_text: Mapped[str] = mapped_column(Text, nullable=False)
    query_purpose: Mapped[str] = mapped_column(String(32), default="initial_discovery")
    priority: Mapped[str] = mapped_column(String(16), default="high")
    wave_number: Mapped[int] = mapped_column(Integer, default=1)
    generated_by: Mapped[str] = mapped_column(String(32), default="planning_agent")
    status: Mapped[str] = mapped_column(String(32), default="pending", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 5. search_executions
class SearchExecutionRow(Base):
    __tablename__ = "search_executions"

    execution_id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_uuid)
    research_id: Mapped[str] = mapped_column(ForeignKey("research_jobs.research_id", ondelete="CASCADE"), index=True)
    query_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    provider: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    attempt_number: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    error_type: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    error_details: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


# 5b. raw_search_results (Phase 2 Step 5)
class RawSearchResultRow(Base):
    __tablename__ = "raw_search_results"

    raw_result_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    research_id: Mapped[str] = mapped_column(ForeignKey("research_jobs.research_id", ondelete="CASCADE"), index=True)
    query_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    execution_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    provider: Mapped[str] = mapped_column(String(64), nullable=False)
    request_status: Mapped[str] = mapped_column(String(32), nullable=False)
    raw_response_json: Mapped[dict] = mapped_column(JSONType, nullable=False)
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 5c. normalized_search_results (Phase 2 Step 7)
class NormalizedSearchResultRow(Base):
    __tablename__ = "normalized_search_results"

    search_result_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    raw_result_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    research_id: Mapped[str] = mapped_column(ForeignKey("research_jobs.research_id", ondelete="CASCADE"), index=True)
    query_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    provider: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    snippet: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    domain: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    published_date: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    rank: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 6. sources (globally reusable)
class SourceRow(Base):
    __tablename__ = "sources"

    source_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    canonical_url: Mapped[str] = mapped_column(String(2048), unique=True, nullable=False, index=True)
    domain: Mapped[Optional[str]] = mapped_column(String(256), nullable=True, index=True)
    source_type: Mapped[str] = mapped_column(String(64), default="other")
    title: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 7. research_sources (many-to-many)
class ResearchSourceRow(Base):
    __tablename__ = "research_sources"
    __table_args__ = (UniqueConstraint("research_id", "source_id", name="uq_research_source"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    research_id: Mapped[str] = mapped_column(ForeignKey("research_jobs.research_id", ondelete="CASCADE"), index=True)
    source_id: Mapped[str] = mapped_column(ForeignKey("sources.source_id", ondelete="CASCADE"), index=True)
    relevance_score: Mapped[float] = mapped_column(Float, default=0.5)
    quality_score: Mapped[float] = mapped_column(Float, default=0.5)
    priority: Mapped[str] = mapped_column(String(16), default="medium")
    selection_status: Mapped[str] = mapped_column(String(32), default="selected")
    acquisition_status: Mapped[str] = mapped_column(String(32), default="pending_acquisition")
    error_type: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    discovered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    last_used_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 8. query_source_discoveries
class QuerySourceDiscoveryRow(Base):
    __tablename__ = "query_source_discoveries"

    discovery_id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_uuid)
    research_id: Mapped[str] = mapped_column(ForeignKey("research_jobs.research_id", ondelete="CASCADE"), index=True)
    query_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    source_id: Mapped[str] = mapped_column(ForeignKey("sources.source_id", ondelete="CASCADE"), index=True)
    execution_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    result_rank: Mapped[int] = mapped_column(Integer, default=1)
    snippet: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    discovered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 8b. acquisition_tasks (Phase 3)
class AcquisitionTaskRow(Base):
    __tablename__ = "acquisition_tasks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    research_id: Mapped[str] = mapped_column(ForeignKey("research_jobs.research_id", ondelete="CASCADE"), index=True)
    acquisition_task_id: Mapped[str] = mapped_column(String(64), nullable=False)
    source_id: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="queued")
    worker_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    retry_attempts: Mapped[int] = mapped_column(Integer, default=0)
    http_status: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    error_type: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 9. document_versions
class DocumentVersionRow(Base):
    __tablename__ = "document_versions"

    document_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    source_id: Mapped[str] = mapped_column(ForeignKey("sources.source_id", ondelete="CASCADE"), index=True)
    research_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    version_number: Mapped[int] = mapped_column(Integer, default=1)
    content_hash: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    content_type: Mapped[str] = mapped_column(String(32), default="webpage")
    title: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    author: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    published_at: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    modified_at: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    observed_at: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    extracted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, index=True)
    extraction_status: Mapped[str] = mapped_column(String(32), default="success")
    extraction_method: Mapped[str] = mapped_column(String(64), default="trafilatura")
    full_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    sections_json: Mapped[Optional[list]] = mapped_column(JSONType, nullable=True)
    storage_path: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)
    freshness_policy: Mapped[str] = mapped_column(String(32), default="periodic")
    freshness_status: Mapped[str] = mapped_column(String(32), default="fresh")
    last_verified_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    valid_until: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    etag: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    last_modified_header: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    tenant_id: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    is_public: Mapped[bool] = mapped_column(Boolean, default=True)


# 10. content_chunks
class ContentChunkRow(Base):
    __tablename__ = "content_chunks"

    chunk_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    document_id: Mapped[str] = mapped_column(ForeignKey("document_versions.document_id", ondelete="CASCADE"), index=True)
    document_version: Mapped[int] = mapped_column(Integer, default=1)
    research_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    source_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    page_number: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    section_heading: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    token_count: Mapped[int] = mapped_column(Integer, default=0)
    content_hash: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    metadata_json: Mapped[Optional[dict]] = mapped_column(JSONType, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 11. chunk_embeddings
class ChunkEmbeddingRow(Base):
    __tablename__ = "chunk_embeddings"

    embedding_id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_uuid)
    chunk_id: Mapped[str] = mapped_column(ForeignKey("content_chunks.chunk_id", ondelete="CASCADE"), index=True)
    embedding: Mapped[list] = mapped_column(EmbeddingType, nullable=False)
    embedding_model: Mapped[str] = mapped_column(String(128), nullable=False)
    model_version: Mapped[str] = mapped_column(String(64), default="1.0")
    embedding_dimensions: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 12. research_evidence
class ResearchEvidenceRow(Base):
    __tablename__ = "research_evidence"

    evidence_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    research_id: Mapped[str] = mapped_column(ForeignKey("research_jobs.research_id", ondelete="CASCADE"), index=True)
    topic_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    requirement_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    chunk_id: Mapped[str] = mapped_column(ForeignKey("content_chunks.chunk_id", ondelete="CASCADE"), index=True)
    verification_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    claim_text: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_type: Mapped[str] = mapped_column(String(32), default="supporting")
    confidence: Mapped[float] = mapped_column(Float, default=0.7)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 13. verification_runs
class VerificationRunRow(Base):
    __tablename__ = "verification_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    verification_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    research_id: Mapped[str] = mapped_column(ForeignKey("research_jobs.research_id", ondelete="CASCADE"), index=True)
    iteration_number: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="running")
    overall_status: Mapped[str] = mapped_column(String(32), default="insufficient")
    coverage_score: Mapped[float] = mapped_column(Float, default=0.0)
    gaps_identified: Mapped[int] = mapped_column(Integer, default=0)
    decision: Mapped[str] = mapped_column(String(32), default="continue_research")
    decision_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


# 14. topic_assessments
class TopicAssessmentRow(Base):
    __tablename__ = "topic_assessments"
    __table_args__ = (UniqueConstraint("verification_id", "topic_id", name="uq_ver_topic"),)

    assessment_id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_uuid)
    verification_id: Mapped[str] = mapped_column(ForeignKey("verification_runs.verification_id", ondelete="CASCADE"), index=True)
    research_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    topic_id: Mapped[str] = mapped_column(String(64), nullable=False)
    coverage_status: Mapped[str] = mapped_column(String(32), nullable=False)
    coverage_score: Mapped[float] = mapped_column(Float, default=0.0)
    evidence_count: Mapped[int] = mapped_column(Integer, default=0)
    dimension_scores_json: Mapped[Optional[dict]] = mapped_column(JSONType, nullable=True)
    identified_gap: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    assessment_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 15. requirement_assessments
class RequirementAssessmentRow(Base):
    __tablename__ = "requirement_assessments"

    requirement_assessment_id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_uuid)
    verification_id: Mapped[str] = mapped_column(ForeignKey("verification_runs.verification_id", ondelete="CASCADE"), index=True)
    research_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    requirement_id: Mapped[str] = mapped_column(String(64), nullable=False)
    coverage_status: Mapped[str] = mapped_column(String(32), nullable=False)
    evidence_count: Mapped[int] = mapped_column(Integer, default=0)
    identified_gap: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    assessment_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 15b. research_gaps (Phase 5)
class ResearchGapRow(Base):
    __tablename__ = "research_gaps"
    requirement_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    gap_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    research_id: Mapped[str] = mapped_column(ForeignKey("research_jobs.research_id", ondelete="CASCADE"), index=True)
    verification_id: Mapped[str] = mapped_column(ForeignKey("verification_runs.verification_id", ondelete="CASCADE"))
    topic_id: Mapped[str] = mapped_column(String(64), nullable=False)
    parent_gap_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    gap_type: Mapped[str] = mapped_column(String(64), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    required_information_json: Mapped[Optional[list]] = mapped_column(JSONType, nullable=True)
    recommended_action: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="open")
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 15c. claim_conflicts (Phase 5)
class ClaimConflictRow(Base):
    __tablename__ = "claim_conflicts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    conflict_code: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    research_id: Mapped[str] = mapped_column(ForeignKey("research_jobs.research_id", ondelete="CASCADE"), index=True)
    topic_id: Mapped[str] = mapped_column(String(64), nullable=False)
    claim_a: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_a_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    claim_b: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_b_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    conflict_description: Mapped[str] = mapped_column(Text, nullable=False)
    resolution_status: Mapped[str] = mapped_column(String(32), default="unresolved")
    resolution_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    verification_id: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 16. research_reports (Phase 6)
class ResearchReportRow(Base):
    __tablename__ = "research_reports"
    __table_args__ = (UniqueConstraint("research_id", "report_version", name="uq_research_report_version"),)
    __table_args__ = (UniqueConstraint("research_id", "report_version", name="uq_research_report_ver"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    report_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    research_id: Mapped[str] = mapped_column(ForeignKey("research_jobs.research_id", ondelete="CASCADE"), index=True)
    report_version: Mapped[int] = mapped_column(Integer, default=1)
    report_status: Mapped[str] = mapped_column(String(32), nullable=False)
    report_content: Mapped[dict] = mapped_column(JSONType, nullable=False)
    schema_version: Mapped[str] = mapped_column(String(16), default="1.0")
    content_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    validated_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 16b. report_sections (Phase 6)
class ReportSectionRow(Base):
    __tablename__ = "report_sections"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    report_id: Mapped[str] = mapped_column(ForeignKey("research_reports.report_id", ondelete="CASCADE"), index=True)
    section_code: Mapped[str] = mapped_column(String(64), nullable=False)
    parent_section_id: Mapped[Optional[str]] = mapped_column(ForeignKey("report_sections.id", ondelete="CASCADE"), nullable=True)
    section_number: Mapped[str] = mapped_column(String(32), nullable=False)
    title: Mapped[str] = mapped_column(String(512), nullable=False)
    content: Mapped[dict] = mapped_column(JSONType, nullable=False)
    display_order: Mapped[int] = mapped_column(Integer, default=0)
    generation_status: Mapped[str] = mapped_column(String(32), default="completed")
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 17. report_citations (Phase 6)
class ReportCitationRow(Base):
    __tablename__ = "report_citations"

    citation_id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_uuid)
    report_id: Mapped[str] = mapped_column(ForeignKey("research_reports.report_id", ondelete="CASCADE"), index=True)
    report_section_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    claim_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    evidence_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    source_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    section_reference: Mapped[str] = mapped_column(String(128), nullable=False)
    citation_order: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 17b. report_validation_results (Phase 6)
class ReportValidationResultRow(Base):
    __tablename__ = "report_validation_results"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    report_id: Mapped[str] = mapped_column(ForeignKey("research_reports.report_id", ondelete="CASCADE"), index=True)
    validation_type: Mapped[str] = mapped_column(String(32), nullable=False)
    validation_status: Mapped[str] = mapped_column(String(32), nullable=False)
    validation_details: Mapped[dict] = mapped_column(JSONType, nullable=False)
    errors_json: Mapped[list] = mapped_column(JSONType, default=list)
    warnings_json: Mapped[list] = mapped_column(JSONType, default=list)
    validated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# 18. research_schedules (Section 21)
class ResearchScheduleRow(Base):
    __tablename__ = "research_schedules"

    schedule_id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    topic: Mapped[str] = mapped_column(Text, nullable=False)
    request_payload_json: Mapped[dict] = mapped_column(JSONType, nullable=False)
    cadence: Mapped[str] = mapped_column(String(32), nullable=False)  # one_time | weekly | monthly | quarterly
    dedup_key: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    last_run_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    next_run_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_research_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class ResearchCheckpointRow(Base):
    __tablename__ = 'research_checkpoints'
    research_id: Mapped[str] = mapped_column(ForeignKey('research_jobs.research_id',ondelete='CASCADE'),primary_key=True)
    state: Mapped[dict] = mapped_column(JSONType,nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),default=_utcnow,onupdate=_utcnow)


class ResearchUsageRow(Base):
    """Durable model budget reservation, separate from replayable phase state."""
    __tablename__ = 'research_usage'
    scope_id: Mapped[str] = mapped_column(String(128),primary_key=True)
    research_id: Mapped[str] = mapped_column(ForeignKey('research_jobs.research_id',ondelete='CASCADE'),index=True)
    reserved_tokens: Mapped[int] = mapped_column(Integer,nullable=False,default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),default=_utcnow,onupdate=_utcnow)


class AcquisitionMetadataRow(Base):
    """Research-scoped acquisition metadata snapshots."""

    __tablename__ = "acquisition_metadata"

    metadata_id: Mapped[str] = mapped_column(
        String(64), primary_key=True
    )

    research_id: Mapped[str] = mapped_column(
        ForeignKey(
            "research_jobs.research_id",
            ondelete="CASCADE"
        ),
        index=True
    )

    source_id: Mapped[str] = mapped_column(
        String(64), nullable=False, index=True
    )

    document_id: Mapped[Optional[str]] = mapped_column(
        String(64), nullable=True, index=True
    )

    parent_source_id: Mapped[Optional[str]] = mapped_column(
        String(64), nullable=True, index=True
    )

    record_type: Mapped[str] = mapped_column(
        String(32), nullable=False
    )

    acquisition_status: Mapped[str] = mapped_column(
        String(32), nullable=False, index=True
    )

    metadata_json: Mapped[dict] = mapped_column(
        JSONType, nullable=False
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow
    )


class StructuredRecordRow(Base):
    """Unverified structured observations with source provenance."""

    __tablename__ = "structured_records"

    record_id: Mapped[str] = mapped_column(
        String(64), primary_key=True
    )

    research_id: Mapped[str] = mapped_column(
        ForeignKey(
            "research_jobs.research_id",
            ondelete="CASCADE"
        ),
        index=True
    )

    document_id: Mapped[str] = mapped_column(
        ForeignKey(
            "document_versions.document_id",
            ondelete="CASCADE"
        ),
        index=True
    )

    source_id: Mapped[str] = mapped_column(
        String(64), index=True
    )

    record_type: Mapped[str] = mapped_column(
        String(32), index=True
    )

    searchable_text: Mapped[str] = mapped_column(
        Text, nullable=False
    )

    verification_status: Mapped[str] = mapped_column(
        String(32), default="unverified"
    )

    record_json: Mapped[dict] = mapped_column(
        JSONType, nullable=False
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow
    )


# Phase 4 composite retrieval indexes

Index(
    "ix_chunks_research_chunk",
    ContentChunkRow.research_id,
    ContentChunkRow.chunk_id
)

Index(
    "ix_embeddings_chunk_model_dims",
    ChunkEmbeddingRow.chunk_id,
    ChunkEmbeddingRow.embedding_model,
    ChunkEmbeddingRow.embedding_dimensions
)

Index(
    "ix_structured_research_type",
    StructuredRecordRow.research_id,
    StructuredRecordRow.record_type
)

Index(
    "ix_structured_research_record",
    StructuredRecordRow.research_id,
    StructuredRecordRow.record_id
)
