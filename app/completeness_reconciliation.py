from collections import Counter
from urllib.parse import urldefrag


def normalize_url(url):
    return urldefrag(url or "")[0]


def reconcile_completeness(handoff, results, output):

    sources_by_url = {
        normalize_url(source.url): source
        for source in handoff.sources
    }

    documents_by_source = {
        document.source_id: document
        for document in output.documents
    }

    chunk_counts = Counter(
        chunk.source_id
        for chunk in output.chunks
    )

    failures_by_source = {}

    for failure in output.failures:
        failures_by_source.setdefault(
            failure.source_id, []
        ).append(failure)

    for document in output.documents:

        result = results.get(document.source_id, {})
        extraction = result.get("extraction") or {}

        resources = list(
            result.get("network_resources", [])
        )

        for section in extraction.get("sections", []):
            resources.extend(
                section.get("resources", [])
            )

        records = []
        seen = set()

        for resource in resources:

            url = normalize_url(resource.get("url"))

            if not url or url in seen:
                continue

            seen.add(url)

            source = sources_by_url.get(url)

            record = {
                "url": url,
                "kind": resource.get("kind", "unknown"),
                "status": "not_acquired",
                "source_id": None,
                "document_id": None,
                "chunks": 0,
                "errors": [],
                "verification_status": "unverified"
            }

            if source is not None:

                source_id = source.source_id

                record["source_id"] = source_id

                acquired = documents_by_source.get(source_id)

                failures = failures_by_source.get(
                    source_id, []
                )

                record["errors"] = [
                    failure.error_type
                    for failure in failures
                ]

                if acquired is not None:

                    record["document_id"] = acquired.document_id

                    record["chunks"] = chunk_counts[source_id]

                    status = (
                        acquired.extraction_metadata
                        .extraction_status
                    )

                    if status == "partial_success":
                        record["status"] = "partially_extracted"

                    elif record["chunks"] > 0:
                        record["status"] = "extracted"

                    else:
                        record["status"] = "missing_chunks"

                else:

                    status = results.get(
                        source_id, {}
                    ).get("status", "not_acquired")

                    if status in (
                        "restricted",
                        "failed",
                        "unsupported"
                    ):
                        record["status"] = status

                    elif status in (
                        "success", "partial_success"
                    ):
                        record["status"] = "missing_document"

            records.append(record)

        counts = Counter(
            record["status"]
            for record in records
        )

        existing = (
            document.extraction_metadata.completeness
            or {}
        )

        document.extraction_metadata.completeness = {
            **existing,
            "resource_reconciliation": {
                "total_discovered": len(records),
                "status_counts": dict(counts),
                "resources": records,
                "unresolved_resources": sum(
                    record["status"] != "extracted"
                    for record in records
                ),
                "completeness_verified": False
            },
            "completeness_verified": False
        }

    return output
