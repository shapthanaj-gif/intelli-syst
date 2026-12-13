"""Bounded ranking and comparison hints; never establish facts or independence."""
import re
import os
from app.measurement_candidates import mentions

def enabled():
    return os.getenv('AXIO_FINAL_EVIDENCE','0')=='1'

def measurement_priority(text, question, context=''):
    from app.evidence_rerank import terms
    q=terms(question); local=terms(text); surrounding=terms(context)
    if not q or not (q & (local | surrounding)): return 0.0
    # Unit-bearing measurements, not years, ranks or chart ticks alone.
    ms=mentions(text,'',limit=12)
    if not ms: return 0.0
    overlap=len(q & local)/len(q)
    inherited=len(q & surrounding)/len(q)
    return min(.45,.30*overlap+.15*inherited) if overlap or inherited>=.4 else 0.0

def attribution(text):
    # Exact, conservative attribution; multiple names remain ambiguous.
    patterns=[r'(?im)^\s*(?:source|data source|original source):[ \t]*([^\n]{2,120})$',
              r'(?i)\b(?:derived from|data provided by|data supplied by)\s+([A-Z][\w &.-]{2,75}?)(?=\s+(?:settled-sale records|bulk property sales|records|dataset|data)\b|[.;\n]|$)']
    found={}
    for pattern in patterns:
        for m in re.finditer(pattern,text):
            name=m.group(1).strip().rstrip('.')
            if name: found[name.casefold()]=(name,m.group(0).strip())
    return next(iter(found.values())) if len(found)==1 else ('','')

def comparison_hints(rows, scopes):
    # Only flag candidate differences, never assert comparable observations.
    out=[]
    for i,x in enumerate(rows):
        for y in rows[i+1:]:
            if x['source_id']==y['source_id']: continue
            a=mentions(x['quote'],'',limit=8); b=mentions(y['quote'],'',limit=8)
            for m in a:
                for n in b:
                    if m.get('currency')!=n.get('currency') or m['unit']!=n['unit'] or m['role_hint']!=n['role_hint'] or m['signed_value']==n['signed_value']: continue
                    out.append({'span_ids':[x['span_id'],y['span_id']], 'raw_values':[m['raw'],n['raw']], 'scope':[scopes.get(x['span_id'],{}),scopes.get(y['span_id'],{})], 'status':'potential_difference_check_metric_scope_methodology'})
                    if len(out)>=8:return out
    return out

def targeted_query(req, assessment):
    from app.query_optimizer import compact
    missing=[r['criterion'] for r in assessment.criterion_diagnostics if not r.get('covered') and r.get('criterion')]
    suffix={'lack_of_source_diversity':'additional independent original evidence records methodology', 'conflicting_evidence':'original records measurement definitions methodology observation period', 'outdated_evidence':'latest published observations reference date'}.get(assessment.gap_type,'original evidence findings methodology')
    return compact(req.get('description',''), *missing, assessment.followup_query, suffix)
