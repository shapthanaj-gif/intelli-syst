from typing import List, Optional, Literal
from pydantic import AliasChoices, BaseModel, ConfigDict, Field, model_validator

PriorityBand = Literal["high", "medium", "low"]
TaskStatus = Literal["queued", "processing", "success", "partial_success",
                     "failed", "restricted", "unsupported", "duplicate"]
PhaseStatus = Literal["completed", "completed_with_warnings", "failed"]


# ---------- INPUT: Phase 2 Search Agent handoff ----------
class Phase2Source(BaseModel):
    model_config = ConfigDict(extra="allow", populate_by_name=True)

    source_id: str
    url: str
    title: Optional[str] = None
    domain: Optional[str] = None
    source_category: Optional[str] = Field(
        default=None, validation_alias=AliasChoices("source_type", "source_category"))
    priority: PriorityBand = Field(
        default="medium", validation_alias=AliasChoices("priority", "priority_band"))
    associated_queries: List[str] = Field(
        default=[], validation_alias=AliasChoices("associated_queries", "discovered_by"))
    associated_subtopics: List[str] = []
    associated_requirements: List[str] = []
    relevance_score: Optional[float] = None
    source_status: Optional[str] = None
    content_status: Optional[str] = None


class SourceCollection(BaseModel):
    total_selected_sources: Optional[int] = None
    sources: List[Phase2Source] = Field(min_length=1)


class Phase2Handoff(BaseModel):
    model_config = ConfigDict(extra="ignore")

    research_id: str
    research_topic: str
    research_objective: Optional[str] = None
    source_collection: SourceCollection
    search_execution_summary: Optional[dict] = None
    next_component: Optional[str] = None

    @model_validator(mode="before")
    @classmethod
    def accept_flat_sources(cls, data):
        if isinstance(data, dict) and "source_collection" not in data and "sources" in data:
            data = {**data, "source_collection": {"sources": data["sources"]}}
        return data

    @property
    def sources(self) -> List[Phase2Source]:
        return self.source_collection.sources


# ---------- tasks ----------
class AcquisitionTask(BaseModel):
    acquisition_task_id: str
    source_id: str
    status: TaskStatus = "queued"
    worker_id: Optional[str] = None
    retry_attempts: int = 0


class AcquisitionBatch(BaseModel):
    research_id: str
    acquisition_batch_id: str
    total_sources: int
    tasks: List[AcquisitionTask]
    rejected: List[dict] = []


# ---------- normalized document ----------
class SourceMetadata(BaseModel):
    title: Optional[str] = None
    author: Optional[str] = None
    published_date: Optional[str] = None
    modified_date: Optional[str] = None
    created_date: Optional[str] = None
    source_url: str
    final_url: Optional[str] = None
    domain: Optional[str] = None


class Section(BaseModel):
    resources: List[dict] = Field(default_factory=list)
    heading: Optional[str] = None
    text: str
    page_numbers: List[int] = []


class DocumentContent(BaseModel):
    text: str
    sections: List[Section] = []


class ExtractionMetadata(BaseModel):
    parent_source_id: Optional[str] = None
    parent_url: Optional[str] = None
    resource_kind: Optional[str] = None
    discovery_depth: int = 0
    embedded_data: List[dict] = Field(default_factory=list)
    chart_data: List[dict] = Field(default_factory=list)
    svg_data: List[dict] = Field(default_factory=list)
    image_ocr: Optional[dict] = None
    completeness: Optional[dict] = None
    quality: Optional[dict] = None
    extraction_method: str
    extraction_status: TaskStatus
    retrieved_at: str
    http_status: Optional[int] = None
    content_type: Optional[str] = None
    original_path: Optional[str] = None
    original_hash: Optional[str] = None
    rendered_path: Optional[str] = None


class DuplicateDetection(BaseModel):
    near_duplicate_candidate: bool = False
    near_duplicate_document_id: Optional[str] = None
    near_duplicate_similarity: Optional[float] = None
    exact_duplicate: bool = False
    matched_document_id: Optional[str] = None


class Document(BaseModel):
    research_id: str
    source_id: str
    document_id: str
    document_version: int = 1
    content_type: Literal["webpage", "pdf", "api", "feed", "text", "docx"]
    source_category: Optional[str] = None
    source_priority: PriorityBand = "medium"
    query_ids: List[str] = []
    subtopic_ids: List[str] = []
    requirement_ids: List[str] = []
    source_metadata: SourceMetadata
    document_content: DocumentContent
    extraction_metadata: ExtractionMetadata
    content_hash: Optional[str] = None
    duplicate_detection: DuplicateDetection = DuplicateDetection()


# ---------- chunks ----------
class ChunkMetadata(BaseModel):
    title: Optional[str] = None
    source_url: str
    final_url: Optional[str] = None
    domain: Optional[str] = None
    published_date: Optional[str] = None
    modified_date: Optional[str] = None
    evidence_context: dict = Field(default_factory=dict)
    retrieved_at: str
    section: Optional[str] = None
    page_numbers: List[int] = []
    content_hash: Optional[str] = None
    extraction_method: str
    source_priority: PriorityBand = "medium"
    source_category: Optional[str] = None


class Chunk(BaseModel):
    research_id: str
    source_id: str
    document_id: str
    document_version: int = 1
    chunk_id: str
    query_ids: List[str] = []
    subtopic_ids: List[str] = []
    requirement_ids: List[str] = []
    metadata: ChunkMetadata
    text: str


# ---------- failures ----------
class FailureRecord(BaseModel):
    source_id: str
    source_url: Optional[str] = None
    source_title: Optional[str] = None
    parent_source_id: Optional[str] = None
    parent_url: Optional[str] = None
    resource_kind: Optional[str] = None
    discovery_depth: int = 0
    query_ids: List[str] = Field(default_factory=list)
    subtopic_ids: List[str] = Field(default_factory=list)
    requirement_ids: List[str] = Field(default_factory=list)
    acquisition_status: TaskStatus
    http_status: Optional[int] = None
    error_type: Optional[str] = None
    retryable: bool = False
    retry_attempts: int = 0
    next_action: Optional[str] = None


# ---------- completion output ----------
class ProcessingSummary(BaseModel):
    total_sources: int
    successfully_acquired: int = 0
    failed: int = 0
    restricted: int = 0
    unsupported: int = 0
    duplicate_content: int = 0
    documents_created: int = 0
    chunks_created: int = 0


class Handoff(BaseModel):
    next_phase: str = "PHASE_4"
    status: Literal["ready", "not_ready"] = "ready"


class Phase3Output(BaseModel):
    research_id: str
    phase: str = "PHASE_3"
    phase_status: PhaseStatus
    processing_summary: ProcessingSummary
    documents: List[Document] = []
    chunks: List[Chunk] = []
    failures: List[FailureRecord] = []
    handoff: Handoff = Handoff()