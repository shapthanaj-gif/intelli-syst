from app.phase2_search import canonical, source_id
from app.resource_acquisition import select_resources
from app.schemas import Phase2Source


def plan_secondary_sources(
    handoff,
    results,
    per_parent=5,
    total_limit=20
):
    children = []

    if per_parent <= 0 or total_limit <= 0:
        return children

    seen = {
        canonical(s.url)
        for s in handoff.sources
    }

    for parent in handoff.sources:
        result = results.get(parent.source_id, {})

        if result.get("status") not in (
            "success", "partial_success"
        ):
            continue

        extraction = result.get("extraction") or {}

        resources = list(
            result.get("network_resources", [])
        )

        for section in extraction.get("sections", []):
            resources.extend(
                section.get("resources", [])
            )

        raw = result.get("raw")

        parent_url = (
            getattr(raw, "final_url", None)
            or parent.url
        )

        selected = select_resources(
            resources,
            parent_url,
            limit=min(per_parent, 5)
        )

        for resource in selected:
            url = resource["url"]

            canonical_url = canonical(url)

            if not canonical_url or canonical_url in seen:
                continue

            seen.add(canonical_url)

            child = Phase2Source(
                source_id=source_id(canonical_url),
                url=url,
                title=resource.get("label") or None,
                priority=parent.priority,
                associated_queries=parent.associated_queries,
                associated_subtopics=parent.associated_subtopics,
                associated_requirements=parent.associated_requirements,
                parent_source_id=parent.source_id,
                parent_url=parent_url,
                resource_kind=resource.get("kind", "attachment"),
                discovery_depth=(
                    getattr(parent, "discovery_depth", 0) + 1
                )
            )

            children.append(child)

            if len(children) >= total_limit:
                return children

    return children
