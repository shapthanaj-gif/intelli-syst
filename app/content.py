from app.phase3_structured import contextual_split
from app.evidence_context import context_hints
from app.phase3_extensions import nearest
import hashlib
import html
import re
import unicodedata
from datetime import datetime, timezone
from urllib.parse import urlparse

from app.schemas import (Chunk, ChunkMetadata, Document, DocumentContent, DuplicateDetection,
                         ExtractionMetadata, FailureRecord, Handoff, Phase3Output,
                         ProcessingSummary, Section, SourceMetadata)

MAX_CHARS = 1500
OVERLAP = 200
MIN_CHARS = 200


# ---------------- cleaning (conservative: numbers, dates, % are never touched) ----------------
def clean_text(text: str, keep_indent: bool = False) -> str:
    text = html.unescape(text or "")
    text = re.sub(r"\\?\[edit\\?\]", "", text)          # Wikipedia edit-link noise
    text = re.sub(r"<sup[^>]*>\s*\\?\[\d+\\?\]\s*</sup>", "", text, flags=re.I)
    text = re.sub(r"(?m)^\s*↑.*$", "", text)
    text = unicodedata.normalize("NFC", text)
    text = text.replace("\u00a0", " ").replace("\u200b", "")
    if keep_indent:
        lines = [ln.rstrip() for ln in text.splitlines()]
    else:
        text = re.sub(r"[ \t]+", " ", text)
        lines = [ln.strip() for ln in text.splitlines()]
    text = "\n".join(lines)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _remove_repeated_lines(sections):
    if len(sections) < 3:
        return sections
    # Only remove recognizable boilerplate at page boundaries. Repetition
    # alone is not evidence of noise (e.g. recurring measurements or units).
    def boundary_noise(line):
        return bool(re.fullmatch(r"(?:page \d+(?: of \d+)?|all rights reserved|confidential)", line.strip(), re.I))
    out = []
    for section in sections:
        lines = section["text"].splitlines()
        kept = [line for i, line in enumerate(lines)
                if not ((i == 0 or i == len(lines)-1) and boundary_noise(line))]
        if any(line.strip() for line in kept):
            out.append({**section, "text": "\n".join(kept).strip()})
    return out


def clean_sections(sections, content_type):
    cleaned = []
    resources=[r for s in sections for r in s.get("resources", [])]
    for s in sections:
        if re.fullmatch(r"references|bibliography|further reading|external links|see also|sources|citations", (s.get("heading") or "").strip(), re.I): continue
        t = clean_text(s.get("text", ""), keep_indent=(content_type == "api"))
        if content_type == 'webpage':
            t='\n'.join(line for line in t.splitlines() if not re.fullmatch(r'(?i)(search(?: [a-z]+)?|print|detail|back to top|noindex endnoindex|graph table|download (?:table|graph) as [a-z ]+|view all releases|\[\s*\])',line.strip()) and not ('{{' in line and '}}' in line)).strip()
        if t:
            cleaned.append({"heading": s.get("heading"), "text": t,
                            "page_numbers": s.get("page_numbers", []), "resources": []})
    if content_type == "pdf":
        cleaned = _remove_repeated_lines(cleaned)
    if cleaned:cleaned[0]["resources"]=resources
    return cleaned


# ---------------- hashing ----------------
def content_hash(text: str) -> str:
    normalized = " ".join(text.split())
    return "sha256:" + hashlib.sha256(normalized.encode("utf-8")).hexdigest()


# ---------------- chunking (structure-aware, sentence-safe, with overlap) ----------------
def split_text(text, max_chars=MAX_CHARS, overlap=OVERLAP):
    units = []
    for para in text.split("\n"):
        para = para.strip()
        if not para:
            continue
        if len(para) <= max_chars:
            units.append(para)
            continue
        for sent in re.split(r"(?<=[.!?])\s+", para):
            while len(sent) > max_chars:
                units.append(sent[:max_chars])
                sent = sent[max_chars:]
            if sent:
                units.append(sent)

    chunks, cur, size = [], [], 0
    for u in units:
        if cur and size + len(u) + 1 > max_chars:
            chunks.append("\n".join(cur))
            tail, t = [], 0
            for x in reversed(cur):
                if t + len(x) + 1 > overlap:
                    break
                tail.insert(0, x)
                t += len(x) + 1
            while tail and t+len(u)+1>max_chars:
                t-=len(tail.pop(0))+1
            cur, size = tail, t
        cur.append(u)
        size += len(u) + 1
    if cur:
        chunks.append("\n".join(cur))
    return chunks


def build_pieces(sections):
    pieces = []
    for s in sections:
        parts = contextual_split(s["text"], s.get("heading")) if " | " in s["text"] and len(s["text"])>MAX_CHARS else split_text(s["text"])
        for i, part in enumerate(parts):
            pieces.append({"section": s["heading"], "text": part,
                           "pages": list(s.get("page_numbers", []))})
    return pieces


# ---------------- final output assembly ----------------
def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _next_action(res):
    et = res.get("error_type")
    if res.get("status") == "restricted":
        return "check_permitted_alternative_source"
    if et == "not_found":
        return "mark_source_unavailable"
    if res.get("retryable"):
        return "retry_later"
    if et == "ocr_required":
        return "review_ocr_availability_or_page_limit"
    if res.get("status") == "unsupported":
        return "unsupported_format"
    return "record_failure"


def build_output(handoff, batch, results) -> Phase3Output:
    src_by_id = {s.source_id: s for s in handoff.sources}
    documents, chunks, failures = [], [], []
    hash_index = {}
    similarity_index = []
    counts = {"success": 0, "failed": 0, "restricted": 0, "unsupported": 0, "duplicate": 0}
    doc_n = chunk_n = 0

    for rej in batch.rejected:
        if rej["reason"] == "already_acquired":
            counts["duplicate"] += 1
            continue
        counts["failed"] += 1
        failures.append(FailureRecord(source_id=rej.get("source_id") or "UNKNOWN",
                                      acquisition_status="failed", error_type=rej["reason"],
                                      next_action="report_to_search_agent"))

    for task in batch.tasks:
        src = src_by_id[task.source_id]
        res = results.get(task.source_id, {})
        status = res.get("status", "failed")
        ext = res.get("extraction")
        raw = res.get("raw")
        retrieved_at = getattr(raw,"retrieved_at",None) or _now()
        domain = src.domain or urlparse(src.url).hostname
        from app.phase2_search import category
        source_category = src.source_category if src.source_category not in (None,"other") else category(src.url)

        sections = []
        if ext and status in ("success", "partial_success"):
            sections = clean_sections(ext["sections"], ext["content_type"])

        if not sections:
            key = status if status in ("restricted", "unsupported") else "failed"
            counts[key] += 1
            failures.append(FailureRecord(
                source_id=src.source_id,
                acquisition_status=key if key != "failed" else "failed",
                http_status=getattr(raw, "http_status", None),
                error_type=res.get("error_type") or "empty_content",
                retryable=bool(res.get("retryable")),
                retry_attempts=res.get("retry_attempts", 0),
                next_action=_next_action(res)))
            continue

        if status == "partial_success":
            failures.append(FailureRecord(source_id=src.source_id,
                acquisition_status="partial_success", error_type=res.get("error_type") or "partial_extraction",
                next_action=_next_action(res)))
        text = "\n\n".join(s["text"] for s in sections)
        h = content_hash(text)

        duplicate = h in hash_index
        matched = hash_index.get(h)
        if duplicate:
            counts["duplicate"] += 1
            failures.append(FailureRecord(
                source_id=src.source_id, acquisition_status="duplicate",
                error_type="duplicate_content", next_action=f"reuse_{hash_index[h]}"))
            # Retain the source-specific provenance instead of discarding its associations.

        doc_n += 1
        doc_id = "DOC-" + hashlib.sha256((handoff.research_id+src.source_id+h).encode()).hexdigest()[:40]
        if not duplicate:
            hash_index[h] = doc_id
            counts["success"] += 1
        (near_id, near_score), signature = nearest(text, similarity_index) if not duplicate else ((None, 0.0), set())
        if signature:
            similarity_index.append((doc_id, signature))
            similarity_index = similarity_index[-50:]
        final_url = getattr(raw, "final_url", None)

        documents.append(Document(
            research_id=handoff.research_id, source_id=src.source_id, document_id=doc_id,
            content_type=ext["content_type"], source_category=source_category,
            source_priority=src.priority, query_ids=src.associated_queries,
            subtopic_ids=src.associated_subtopics, requirement_ids=src.associated_requirements,
            source_metadata=SourceMetadata(
                title=ext.get("title") or src.title, author=ext.get("author"),
                published_date=str(ext["published_date"]) if ext.get("published_date") else None,
                modified_date=ext.get("modified_date"),created_date=ext.get("created_date"),
                source_url=src.url, final_url=final_url, domain=domain),
            document_content=DocumentContent(text=text, sections=[Section(**s) for s in sections]),
            extraction_metadata=ExtractionMetadata(
                parent_source_id=getattr(src, "parent_source_id", None),
                parent_url=getattr(src, "parent_url", None),
                resource_kind=getattr(src, "resource_kind", None),
                discovery_depth=getattr(src, "discovery_depth", 0),
                embedded_data=ext.get("embedded_data", []),
                chart_data=ext.get("chart_data", []),
                svg_data=ext.get("svg_data", []),
                image_ocr=ext.get("image_ocr"),
                completeness=ext.get("completeness"),
                quality=ext.get("quality"),
                extraction_method=ext["method"], extraction_status=status,
                retrieved_at=retrieved_at, http_status=getattr(raw, "http_status", None),
                content_type=getattr(raw, "content_type", None)),
            content_hash=h, duplicate_detection=DuplicateDetection(exact_duplicate=duplicate, matched_document_id=matched, near_duplicate_candidate=bool(near_id), near_duplicate_document_id=near_id, near_duplicate_similarity=near_score if near_id else None)))

        for piece_index,piece in enumerate(build_pieces(sections),1):
            chunk_n += 1
            chunks.append(Chunk(
                research_id=handoff.research_id, source_id=src.source_id, document_id=doc_id,
                chunk_id="CHUNK-" + hashlib.sha256((doc_id+":"+str(piece_index)).encode()).hexdigest()[:40], query_ids=src.associated_queries,
                subtopic_ids=src.associated_subtopics, requirement_ids=src.associated_requirements,
                metadata=ChunkMetadata(
                    title=ext.get("title") or src.title, source_url=src.url, final_url=final_url,
                    domain=domain,
                    published_date=str(ext["published_date"]) if ext.get("published_date") else None,
                    modified_date=ext.get("modified_date"), evidence_context=context_hints(piece["text"]),
                    retrieved_at=retrieved_at, section=piece["section"], page_numbers=piece["pages"],
                    content_hash=h, extraction_method=ext["method"],
                    source_priority=src.priority, source_category=source_category),
                text=piece["text"]))


    # Preserve provenance even when no document exists.
    for failure in failures:
        source = src_by_id.get(failure.source_id)

        if source is None:
            continue

        failure.source_url = source.url
        failure.source_title = source.title
        failure.parent_source_id = getattr(
            source, "parent_source_id", None
        )
        failure.parent_url = getattr(
            source, "parent_url", None
        )
        failure.resource_kind = getattr(
            source, "resource_kind", None
        )
        failure.discovery_depth = getattr(
            source, "discovery_depth", 0
        )
        failure.query_ids = list(
            source.associated_queries
        )
        failure.subtopic_ids = list(
            source.associated_subtopics
        )
        failure.requirement_ids = list(
            source.associated_requirements
        )

        result = results.get(failure.source_id, {})
        raw = result.get("raw")

        if failure.acquisition_status != "duplicate":
            if failure.http_status is None:
                failure.http_status = getattr(
                    raw, "http_status", None
                )

            failure.retry_attempts = result.get(
                "retry_attempts",
                failure.retry_attempts
            )

            failure.retryable = bool(result.get(
                "retryable",
                failure.retryable
            ))

    n_problem = counts["failed"] + counts["restricted"] + counts["unsupported"] + counts["duplicate"]
    if not chunks:
        phase_status = "failed"
    elif n_problem == 0 and not failures:
        phase_status = "completed"
    else:
        phase_status = "completed_with_warnings"

    return Phase3Output(
        research_id=handoff.research_id, phase_status=phase_status,
        processing_summary=ProcessingSummary(
            total_sources=batch.total_sources, successfully_acquired=counts["success"],
            failed=counts["failed"], restricted=counts["restricted"],
            unsupported=counts["unsupported"], duplicate_content=counts["duplicate"],
            documents_created=len(documents), chunks_created=len(chunks)),
        documents=documents, chunks=chunks, failures=failures,
        handoff=Handoff(next_phase="PHASE_4", status="ready" if chunks else "not_ready"))