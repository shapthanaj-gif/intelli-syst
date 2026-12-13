"""Relational storage and research-scoped hybrid retrieval."""
import math, hashlib, asyncio
from collections import Counter
from app.evidence_context import enrich_metadata
from app.structured_index import persist_structured_records
from datetime import datetime, timezone
from sqlalchemy import select, func, text
from app.database.session import get_db_session
from app.database.models import *
from app.phase2_search import tokens
from app.config.settings import get_settings


def register_acquired_sources(db, output):
    from urllib.parse import urlsplit
    from app.phase2_search import canonical, category

    rid = output.research_id

    for document in output.documents:

        sid = document.source_id
        url = canonical(document.source_metadata.source_url)

        if not url:
            raise ValueError("Invalid acquired source URL")

        existing = db.get(SourceRow, sid)

        if existing is None:

            same_url = db.scalar(
                select(SourceRow).where(
                    SourceRow.canonical_url == url
                )
            )

            if same_url is not None:
                raise ValueError(
                    "Source identity conflict: "
                    + sid + " versus " + same_url.source_id
                )

            db.add(SourceRow(
                source_id=sid,
                canonical_url=url,
                domain=urlsplit(url).hostname,
                source_type=category(url),
                title=document.source_metadata.title
            ))

            db.flush()

        association = db.scalar(
            select(ResearchSourceRow).where(
                ResearchSourceRow.research_id == rid,
                ResearchSourceRow.source_id == sid
            )
        )

        if association is None:

            db.add(ResearchSourceRow(
                research_id=rid,
                source_id=sid,
                acquisition_status=(
                    document.extraction_metadata.extraction_status
                )
            ))

            db.flush()



def register_failed_sources(db, output):
    from urllib.parse import urlsplit
    from app.phase2_search import canonical, category

    rid = output.research_id

    for failure in output.failures:

        if failure.acquisition_status == "duplicate":
            continue

        sid = failure.source_id
        existing = db.get(SourceRow, sid)

        if existing is None:

            if not failure.source_url:
                continue

            url = canonical(failure.source_url)

            if not url:
                continue

            try:
                parsed = urlsplit(url)

                if (
                    parsed.scheme not in ("http", "https")
                    or not parsed.hostname
                    or parsed.username
                    or parsed.password
                ):
                    continue

            except ValueError:
                continue

            same_url = db.scalar(
                select(SourceRow).where(
                    SourceRow.canonical_url == url
                )
            )

            if same_url is not None:
                raise ValueError(
                    "Failed source identity conflict: "
                    + sid + " versus " + same_url.source_id
                )

            db.add(SourceRow(
                source_id=sid,
                canonical_url=url,
                domain=parsed.hostname,
                source_type=category(url),
                title=failure.source_title
            ))

            db.flush()

        association = db.scalar(
            select(ResearchSourceRow).where(
                ResearchSourceRow.research_id == rid,
                ResearchSourceRow.source_id == sid
            )
        )

        if association is None:

            db.add(ResearchSourceRow(
                research_id=rid,
                source_id=sid,
                acquisition_status=failure.acquisition_status,
                error_type=failure.error_type
            ))

            db.flush()



def persist_acquisition_metadata(db, output):
    import json

    rid = output.research_id
    records = []

    for document in output.documents:

        payload = document.model_dump(
            mode="json",
            exclude={"document_content"}
        )

        records.append({
            "research_id": rid,
            "source_id": document.source_id,
            "document_id": document.document_id,
            "parent_source_id": (
                document.extraction_metadata.parent_source_id
            ),
            "record_type": "document",
            "acquisition_status": (
                document.extraction_metadata.extraction_status
            ),
            "metadata_json": payload
        })

    for failure in output.failures:

        records.append({
            "research_id": rid,
            "source_id": failure.source_id,
            "document_id": None,
            "parent_source_id": failure.parent_source_id,
            "record_type": "failure",
            "acquisition_status": failure.acquisition_status,
            "metadata_json": failure.model_dump(mode="json")
        })

    seen = set()

    for record in records:

        serialized = json.dumps(
            record,
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
            allow_nan=False
        )

        metadata_id = hashlib.sha256(
            serialized.encode("utf-8")
        ).hexdigest()

        if metadata_id in seen:
            continue

        seen.add(metadata_id)

        if db.get(AcquisitionMetadataRow, metadata_id) is None:

            db.add(AcquisitionMetadataRow(
                metadata_id=metadata_id,
                **record
            ))


async def store_output(output, gateway):
    rid=output.research_id
    duplicate_metadata={d.document_id:d.duplicate_detection.model_dump() for d in output.documents}
    with get_db_session(write=True) as db:
        job=db.scalar(select(ResearchJobRow).where(ResearchJobRow.research_id==rid))
        register_acquired_sources(db, output)
        register_failed_sources(db, output)
        for d in output.documents:
            old=db.get(DocumentVersionRow,d.document_id)
            if old: d.document_version=old.version_number
            else:
                db.scalar(select(SourceRow).where(SourceRow.source_id==d.source_id).with_for_update())
                same_version=db.scalar(select(func.max(DocumentVersionRow.version_number)).where(DocumentVersionRow.source_id==d.source_id,DocumentVersionRow.content_hash==d.content_hash))
                d.document_version=same_version or ((db.scalar(select(func.max(DocumentVersionRow.version_number)).where(DocumentVersionRow.source_id==d.source_id)) or 0)+1)
                db.add(DocumentVersionRow(document_id=d.document_id,source_id=d.source_id,research_id=rid,version_number=d.document_version,content_hash=d.content_hash,content_type=d.content_type,title=d.source_metadata.title,author=d.source_metadata.author,published_at=d.source_metadata.published_date,modified_at=d.source_metadata.modified_date,extraction_method=d.extraction_metadata.extraction_method,extraction_status=d.extraction_metadata.extraction_status,extracted_at=datetime.fromisoformat(d.extraction_metadata.retrieved_at.replace("Z","+00:00")),full_text=d.document_content.text,sections_json=[s.model_dump() for s in d.document_content.sections],storage_path=d.extraction_metadata.rendered_path or d.extraction_metadata.original_path,tenant_id=job.tenant_id,is_public=False,freshness_status='unverified'))
            assoc=db.scalar(select(ResearchSourceRow).where(ResearchSourceRow.research_id==rid,ResearchSourceRow.source_id==d.source_id))
            if assoc:assoc.acquisition_status=d.extraction_metadata.extraction_status
        db.flush()
        versions={d.document_id:d.document_version for d in output.documents}
        for i,c in enumerate(output.chunks):
            c.document_version=versions[c.document_id]
            existing=db.get(ContentChunkRow,c.chunk_id)
            if not existing:db.add(ContentChunkRow(chunk_id=c.chunk_id,document_id=c.document_id,document_version=c.document_version,research_id=rid,source_id=c.source_id,chunk_index=i,content=c.text,page_number=next(iter(c.metadata.page_numbers),None),section_heading=c.metadata.section,token_count=len(c.text.split()),content_hash=hashlib.sha256(c.text.encode()).hexdigest(),metadata_json={**c.model_dump(exclude={'text'}), 'duplicate_detection':duplicate_metadata[c.document_id]}))
        for f in output.failures:
            assoc=db.scalar(select(ResearchSourceRow).where(ResearchSourceRow.research_id==rid,ResearchSourceRow.source_id==f.source_id))
            if assoc and f.acquisition_status!='duplicate':assoc.acquisition_status=f.acquisition_status;assoc.error_type=f.error_type
        persist_acquisition_metadata(db, output)
        structured_warnings = persist_structured_records(db, output)
    warnings=list(structured_warnings)
    model=get_settings().ollama_embed_model
    for i in range(0,len(output.chunks),24):
        cs=output.chunks[i:i+24]
        with get_db_session() as db:
            existing=set(db.scalars(select(ChunkEmbeddingRow.chunk_id).where(ChunkEmbeddingRow.chunk_id.in_([c.chunk_id for c in cs]),ChunkEmbeddingRow.embedding_model==model)))
            pending=[c for c in cs if c.chunk_id not in existing]
            if not pending:continue
            # Reuse identical chunk text within the same tenant only; the new
            # chunk retains its own source, research and document provenance.
            hashes={hashlib.sha256(c.text.encode()).hexdigest() for c in pending}
            tenant=db.scalar(select(ResearchJobRow.tenant_id).where(ResearchJobRow.research_id==rid))
            cached={}
            for digest,content,v in db.execute(select(ContentChunkRow.content_hash,ContentChunkRow.content,ChunkEmbeddingRow.embedding).join(ChunkEmbeddingRow,ChunkEmbeddingRow.chunk_id==ContentChunkRow.chunk_id).join(ResearchJobRow,ResearchJobRow.research_id==ContentChunkRow.research_id).where(ResearchJobRow.tenant_id==tenant,ContentChunkRow.content_hash.in_(hashes),ChunkEmbeddingRow.embedding_model==model,ChunkEmbeddingRow.embedding_dimensions==768).limit(500)):
                if valid_vector(v):cached[(digest,content)]=list(v)
            missing=[];vectors_by_id={}
            for c in pending:
                key=(hashlib.sha256(c.text.encode()).hexdigest(),c.text)
                if key in cached:vectors_by_id[c.chunk_id]=cached[key]
                else:missing.append(c)
        try:
            if missing:
                vectors=await gateway.embed([c.text for c in missing])
                if len(vectors)!=len(missing) or any(not valid_vector(v) for v in vectors):raise ValueError('embedding count, dimension or value mismatch')
                vectors_by_id.update((c.chunk_id,v) for c,v in zip(missing,vectors))
            with get_db_session(write=True) as db:
                for c in pending:
                    if not db.scalar(select(ChunkEmbeddingRow).where(ChunkEmbeddingRow.chunk_id==c.chunk_id,ChunkEmbeddingRow.embedding_model==model)):
                        v=vectors_by_id[c.chunk_id];db.add(ChunkEmbeddingRow(chunk_id=c.chunk_id,embedding=v,embedding_model=model,embedding_dimensions=len(v)))
        except Exception as e:
            warnings.append('Embeddings unavailable: '+type(e).__name__)
    return warnings

def valid_vector(v, dimensions=768):
    try:
        if len(v) != dimensions:
            return False

        # Fast path for ordinary Python float vectors.
        if type(v) in (list, tuple) and all(
            type(x) is float for x in v
        ):
            if not all(map(math.isfinite, v)):
                return False

            norm = math.hypot(*v)
            return math.isfinite(norm) and norm > 0

        # Preserve legacy validation for other types.
        if any(
            isinstance(x, (bool, str))
            or not math.isfinite(float(x))
            for x in v
        ):
            return False

        norm = math.hypot(*v)
        return math.isfinite(norm) and norm > 0

    except (TypeError, ValueError, OverflowError):
        return False


def cosine(a,b):
    try:
        if len(a)!=len(b) or not valid_vector(a,len(a)) or not valid_vector(b,len(b)):return 0.0
        na,nb=math.hypot(*a),math.hypot(*b)
        return max(-1.0,min(1.0,math.fsum((x/na)*(y/nb) for x,y in zip(a,b))))
    except (TypeError,ValueError,OverflowError):return 0.0



def cosine_validated(a, b):
    """Exact cosine for previously validated vectors."""
    try:
        if len(a) != len(b):
            return 0.0

        na, nb = math.hypot(*a), math.hypot(*b)

        if not (
            math.isfinite(na)
            and math.isfinite(nb)
            and na > 0
            and nb > 0
        ):
            return 0.0

        return max(
            -1.0,
            min(
                1.0,
                math.fsum(
                    (x / na) * (y / nb)
                    for x, y in zip(a, b)
                )
            )
        )

    except (TypeError, ValueError, OverflowError):
        return 0.0


def rank_fusion(lexical, semantic, constant=60):
    """Fuse positive channel rankings; ties share rank, absent channels add nothing."""
    out=Counter()
    for channel in (lexical,semantic):
        previous=None; rank=0
        for i,(key,value) in enumerate(sorted(channel.items(),key=lambda x:(-x[1],x[0])),1):
            if not math.isfinite(value) or value<=0:continue
            if value!=previous:rank=i;previous=value
            out[key]+=1/(constant+rank)
    return dict(out)


def diverse_ranked(rows, score, k):
    """Keep exact chunks, prefer distinct sources, then fill by relevance."""
    if k<=0:return []
    ranked=sorted(rows,key=lambda c:(-score(c),c.chunk_id))
    if not ranked:return []
    # Diversity cannot promote weak matches ahead of substantially stronger evidence.
    floor=score(ranked[0])*.55
    ranked=[c for c in ranked if score(c)>=floor]
    chosen=[]; hashes=set(); sources=set()
    for distinct in (True,False):
        for c in ranked:
            if c.content_hash in hashes or (distinct and c.source_id in sources):continue
            chosen.append(c);hashes.add(c.content_hash);sources.add(c.source_id)
            if len(chosen)>=k:return chosen
    return chosen



def select_hybrid_candidates(
    rows,
    score,
    lexical,
    semantic,
    k,
    semantic_threshold=0.80
):
    """Preserve strong semantic-only candidates."""

    selected = diverse_ranked(rows, score, k)

    if k < 2 or not selected:
        return selected

    selected_ids = {
        c.chunk_id for c in selected
    }

    selected_hashes = {
        c.content_hash for c in selected
    }

    # Existing semantic-only coverage is sufficient.
    if any(
        lexical.get(c.chunk_id, 0.0) == 0.0
        and semantic.get(c.chunk_id, 0.0)
            >= semantic_threshold
        for c in selected
    ):
        return selected

    candidates = [
        c for c in rows
        if c.chunk_id not in selected_ids
        and c.content_hash not in selected_hashes
        and lexical.get(c.chunk_id, 0.0) == 0.0
        and semantic.get(c.chunk_id, 0.0)
            >= semantic_threshold
    ]

    if not candidates:
        return selected

    candidates.sort(
        key=lambda c: (
            -semantic[c.chunk_id],
            -score(c),
            c.chunk_id
        )
    )

    best = candidates[0]

    if len(selected) < k:
        selected.append(best)
    else:
        selected[-1] = best

    return selected


def iter_chunk_batches(db, rid, candidate_ids=None, batch_size=200):
    """Load research-scoped chunks using keyset pagination."""

    if candidate_ids is not None:
        ordered = sorted(set(candidate_ids))

        for offset in range(0, len(ordered), batch_size):
            batch = ordered[offset:offset + batch_size]

            rows = db.scalars(
                select(ContentChunkRow).where(
                    ContentChunkRow.research_id == rid,
                    ContentChunkRow.chunk_id.in_(batch)
                ).order_by(ContentChunkRow.chunk_id)
            ).all()

            if rows:
                yield rows

        return

    last_id = None

    while True:

        statement = select(ContentChunkRow).where(
            ContentChunkRow.research_id == rid
        )

        if candidate_ids is not None:
            statement = statement.where(
                ContentChunkRow.chunk_id.in_(candidate_ids)
            )

        if last_id is not None:
            statement = statement.where(
                ContentChunkRow.chunk_id > last_id
            )

        rows = db.scalars(
            statement
            .order_by(ContentChunkRow.chunk_id)
            .limit(batch_size)
        ).all()

        if not rows:
            break

        last_id = rows[-1].chunk_id

        yield rows

        if len(rows) < batch_size:
            break


def candidate_bm25(query_terms, documents):
    """Normalized BM25 over the research-scoped eligible candidate pool."""
    if not documents:
        return {}
    count = len(documents)
    avg = max(1.0, sum(length for length, _ in documents.values()) / count)
    df = Counter(term for _, frequencies in documents.values() for term in frequencies)
    scores = {}
    for key, (length, frequencies) in documents.items():
        norm = 1.2 * (0.25 + 0.75 * length / avg)
        scores[key] = sum(
            math.log1p((count - df[t] + 0.5) / (df[t] + 0.5))
            * f * 2.2 / (f + norm)
            for t, f in frequencies.items() if t in query_terms
        )
    peak = max(scores.values(), default=0.0)
    return {key: value / peak if peak else 0.0 for key, value in scores.items()}


async def retrieve(rid, requirement, gateway, k=5):
    if k<=0:return []
    q=' '.join(dict.fromkeys((requirement.get('search_context','')+' '+requirement['description']).split())); ir=requirement['requirement_id']; words=tokens(q); focus=tokens(requirement['description'])
    try: vector=(await asyncio.wait_for(gateway.embed([q]),timeout=10))[0]
    except Exception:vector=None
    vector=list(vector) if valid_vector(vector) else None
    with get_db_session() as db:
        import os
        import logging

        indexed = (
            db.bind.dialect.name == "sqlite"
            and os.getenv("AXIO_INDEXED_RETRIEVAL", "0") == "1"
        )

        if indexed:
            db.execute(text("BEGIN"))

        cached_semantic_scores = None

        # Discoveries for later queries may point to an already acquired source.
        associated=select(QuerySourceDiscoveryRow.source_id).join(SearchQueryRow,(SearchQueryRow.research_id==QuerySourceDiscoveryRow.research_id)&(SearchQueryRow.query_id==QuerySourceDiscoveryRow.query_id)).where(SearchQueryRow.research_id==rid,SearchQueryRow.requirement_id==ir)
        found=set(db.scalars(associated))
        # Native PostgreSQL text/vector retrieval; SQLite development uses bounded lexical/cosine retrieval.
        if db.bind.dialect.name=='postgresql':
            params={'rid':rid,'ir':ir,'q':q,'n':100,'model':get_settings().ollama_embed_model}
            base="c.research_id=:rid"
            sql="SELECT c.chunk_id FROM content_chunks c WHERE "+base+" ORDER BY ts_rank_cd(to_tsvector('simple',c.content),plainto_tsquery('simple',:q)) DESC,c.chunk_id LIMIT :n"
            candidate_ids=set(db.execute(text(sql),params).scalars())
            if vector and len(vector)==768:
                params['v']='['+','.join(str(float(v)) for v in vector)+']'
                sql="SELECT c.chunk_id FROM content_chunks c JOIN chunk_embeddings e ON e.chunk_id=c.chunk_id WHERE "+base+" AND e.embedding_model=:model ORDER BY e.embedding <=> CAST(:v AS vector) LIMIT :n"
                candidate_ids.update(db.execute(text(sql),params).scalars())
        else:
            candidate_ids = None

            if indexed:
                try:
                    from app.exact_token_index import (
                        exact_candidate_ids
                    )
                    from app.semantic_discovery import (
                        discover_semantic_candidates
                    )

                    lexical_ids = exact_candidate_ids(
                        db, rid, words
                    )

                    if lexical_ids is not None:

                        semantic_ids = (
                            discover_semantic_candidates(
                                db, rid, vector
                            )
                            if vector is not None
                            else {}
                        )

                        candidate_ids = (
                            lexical_ids | set(semantic_ids)
                        )

                        cached_semantic_scores = semantic_ids

                except Exception as exc:
                    logging.getLogger(__name__).warning(
                        "Indexed retrieval fallback: %s",
                        type(exc).__name__
                    )
                    candidate_ids = None
                    cached_semantic_scores = None

        from types import SimpleNamespace

        quality = os.getenv("AXIO_PHASE4_QUALITY", "0") == "1"
        bm25_documents = {}
        lexical = {}
        semantic = {}
        association = {}
        eligible = []

        model = get_settings().ollama_embed_model

        for rows in iter_chunk_batches(
            db, rid, candidate_ids, batch_size=200
        ):

            ids = [c.chunk_id for c in rows]
            em = {}

            if (
                vector and ids
                and cached_semantic_scores is None
            ):

                from app.embedding_selection import (
                    select_valid_embeddings
                )

                em = dict(select_valid_embeddings(
                    db, rid, model, chunk_ids=ids
                ))

            for c in rows:

                terms = tokens(c.content)

                lex = len(words & terms) / max(1, len(words))

                focused = (
                    len(focus & terms) / max(1, len(focus))
                )

                if cached_semantic_scores is not None:
                    sem = cached_semantic_scores.get(
                        c.chunk_id, 0.0
                    )
                else:
                    sem = (
                        cosine_validated(vector, em[c.chunk_id])
                        if vector and c.chunk_id in em
                        else 0.0
                    )

                if not (words & terms or sem >= .35):
                    continue

                eligible.append(SimpleNamespace(
                    chunk_id=c.chunk_id,
                    source_id=c.source_id,
                    content_hash=c.content_hash
                ))

                if quality:
                    import re
                    raw_terms = re.findall(r"\w+", c.content.casefold())
                    frequencies = Counter(t for t in raw_terms if t in words)
                    bm25_documents[c.chunk_id] = (len(raw_terms), frequencies)
                lexical[c.chunk_id] = lex * .30 + focused * .35

                semantic[c.chunk_id] = (
                    sem if sem >= .35 else 0.0
                )

                association[c.chunk_id] = (
                    .05 if (
                        c.source_id in found
                        or ir in (
                            c.metadata_json or {}
                        ).get("requirement_ids", [])
                    ) else 0.0
                )

            em.clear()

        bm25 = candidate_bm25(words, bm25_documents) if quality else {}
        if quality:
            lexical = {key: .65 * value + .35 * .65 * bm25.get(key, 0.0)
                       for key, value in lexical.items()}
        fused=rank_fusion(lexical,semantic)
        def score(c):
            key=c.chunk_id
            # Keep absolute relevance dominant; RRF adds a bounded rank signal.
            return lexical[key]+semantic[key]*.30+association[key]+.10*fused.get(key,0)*30.5
        out=[]
        for candidate in select_hybrid_candidates(
            eligible, score, lexical, semantic, k
        ):

            c = db.scalar(
                select(ContentChunkRow).where(
                    ContentChunkRow.research_id == rid,
                    ContentChunkRow.chunk_id == candidate.chunk_id
                )
            )

            if c is None:
                continue

            metadata=enrich_metadata((c.metadata_json or {}).get('metadata',{}),c.content)
            pub=metadata.get('published_date');age=None
            if pub:
                try: age=(datetime.now(timezone.utc).date()-datetime.fromisoformat(pub.replace('Z','+00:00')).date()).days
                except ValueError:pass
            metadata['publication_age_days']=age
            metadata['duplicate_detection']=(c.metadata_json or {}).get('duplicate_detection',{})
            metadata['retrieval_channels']={'lexical':lexical[c.chunk_id],'semantic':semantic[c.chunk_id],'rrf':fused.get(c.chunk_id,0)}
            if quality:
                metadata['retrieval_channels']['bm25'] = bm25.get(c.chunk_id, 0.0)
            metadata['freshness_note']='Publication date unknown; inspect explicit data update and observation period hints separately. Retrieval date is not data freshness.' if age is None else 'Publication age is not observation age; assess validity against requirement.'
            out.append(dict(chunk_id=c.chunk_id,source_id=c.source_id,document_id=c.document_id,document_version=c.document_version,text=c.content,metadata=metadata,score=score(c)))
            if len(out)>=k:break
        return out
