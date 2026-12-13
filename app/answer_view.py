"""Read-only claim ledger projection of persisted, citation-validated reports."""
def claim_sources_view(report):
    # Accept API envelope, report envelope, or the report body itself.
    while isinstance(report.get('report'), dict) and 'report' in report['report']:
        report = report['report']
    body = report if 'chapters' in report else report.get('report') or {}
    metadata = body.get('metadata') or {}
    refs={r['source_id']:r for r in body.get('references',[])}
    claims=[]
    for chapter in body.get('chapters',[]):
        for section in chapter.get('sections',[]):
            for claim in section.get('claims',[]):
                claims.append({'claim_id':claim['claim_id'],'text':claim['text'],
                    'status':claim.get('claim_type','factual'),'evidence_ids':claim['evidence_ids'],
                    'sources':[refs[s] for s in claim['source_ids'] if s in refs]})
    return {'research_id':report.get('research_id') or metadata.get('research_id'),'report_id':report.get('report_id') or metadata.get('report_id'),
            'report_status':report.get('report_status') or metadata.get('report_status'),'claims':claims}


def consolidated_rows(report):
    """Deduplicate exact observations across requirements, preserving citations."""
    rows=[]; seen=set()
    for claim in claim_sources_view(report)['claims']:
        if claim['status']=='source_attributed_summary':continue
        for source in claim['sources']:
            key=(source['source_id'],' '.join(claim['text'].split()))
            if key in seen:continue
            seen.add(key)
            rows.append({'Source':source.get('title') or source['url'],
                         'Observation':claim['text'], 'URL':source['url'],
                         'Status':'Model-assessed finding' if claim['status']=='factual' else 'Source-reported; not independently verified'})
    return rows

def answer_summary(report):
    """Exact source observations, grouped without inferring comparable measurements."""
    rows = consolidated_rows(report)
    groups = {}
    for row in rows:
        groups.setdefault(row["URL"], []).append(row)
    return list(groups.values())
