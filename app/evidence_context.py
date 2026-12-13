"""Conservative, verbatim context hints; never infer publication dates from data dates."""
import re
from datetime import date

_UPDATE = re.compile(r'\b(?:data\s+(?:last\s+)?updated|data\s+as\s+of|dataset\s+(?:last\s+)?updated)\s*[:–-]?\s*(\d{4}-\d{2}-\d{2})\b', re.I)
_PERIOD = re.compile(r'\b(?:trailing|rolling|last|previous|past)\s+\d+[- ](?:months?|years?|days?)\b|\b(?:19|20)\d{2}\s*[–—-]\s*(?:19|20)\d{2}\b', re.I)
_WINDOW = re.compile(r'\b(?:over\s+)?(?:the\s+)?\d+[- ](?:months?|years?|days?)\s+(?:prior\s+to|preceding|before|ending|to)\s+[^.;]{1,80}', re.I)
_MONTH = r'(?:January|February|March|April|May|June|July|August|September|October|November|December|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)'
_QUARTER = re.compile(r'\b'+_MONTH+r'\s+quarter\s+\d{4}\b',re.I)
_MONTH_YEAR = re.compile(r'\b'+_MONTH+r'-\d{2,4}\b',re.I)
_REFERENCE = re.compile(r'\b(?:to|ending|as of|through)\s+(?:\d{1,2}\s+'+_MONTH+r'\s+\d{4}|\d{4}-\d{2}-\d{2})\b',re.I)
_ATTRIBUTION = re.compile(r'\b(?:derived from|built on|source:|data (?:from|provided by))\s+([^\n.;]{3,160})', re.I)

def context_hints(text):
    updates=[]
    for m in _UPDATE.finditer(text):
        try: date.fromisoformat(m.group(1))
        except ValueError: continue
        item={'date':m.group(1),'quote':m.group(0)}
        if item not in updates: updates.append(item)
    return {'data_update_dates':updates[:8],
            'observation_period_mentions':list(dict.fromkeys(m.group(0) for pattern in (_WINDOW,_QUARTER,_MONTH_YEAR,_PERIOD) for m in pattern.finditer(text)))[:12],
            'measurement_window_mentions':list(dict.fromkeys(m.group(0) for m in _WINDOW.finditer(text) if re.search(r'prior\s+to|preceding|before',m.group(0),re.I)))[:8],
            'reference_date_mentions':list(dict.fromkeys(m.group(0) for m in _REFERENCE.finditer(text)))[:8],
            'attribution_mentions':list(dict.fromkeys(m.group(0) for m in _ATTRIBUTION.finditer(text)))[:8]}

def enrich_metadata(metadata,text):
    result=dict(metadata)
    result['evidence_context']=context_hints(text)
    result['measurement_candidates']=measurement_hints(text,result)
    return result


def measurement_hints(text, metadata=None, limit=12):
    """Bounded proposals from source spans, not verified facts or inferred dates."""
    from app.measurement_candidates import mentions
    from app.context_rules import rules
    out=[]
    metadata=metadata or {}
    heading = None
    for line in text[:16000].splitlines():
        if not line.strip(): heading=None
        if line.rstrip().endswith(':') and not mentions(line,''): heading=line.strip()
        elif heading and not re.match(r'\s*(?:increased|decreased|rose|fell|declined|grew|dropped)\b',line,re.I): heading=None
        # Split sentences conservatively; never split decimal numbers.
        for paragraph in re.split(r'(?<=[.!?])\s+(?=[A-Z])',line):
            paragraph=paragraph.strip()
            if not paragraph or len(paragraph)>1500:continue
            for c in mentions(paragraph,metadata.get('source_url',''),metadata.get('section') or '',limit=limit):
                c['context_proposals']=rules(c, shared_heading=heading, chunk_text=text[:16000])
                # Keep the exact source sentence once, not duplicated per field.
                out.append({k:c[k] for k in ('raw','value','signed_value','direction_quote','unit','scale','currency','role_hint','paragraph','offset','context_proposals','status')})
                if len(out)>=limit:return out
    return out
