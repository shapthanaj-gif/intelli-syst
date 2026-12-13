"""Conservative English source-span hints; never promote to reviewed evidence."""
import re
from app.measurement_candidates import mentions

# Restrict automatic extraction to a simple shared subject followed by a verb.
SUBJECT=re.compile(r'^(?:The\s+)?(?P<metric>(?:total|mean|median|average|annual|monthly|quarterly|net|gross)\s+[A-Za-z][A-Za-z -]{1,110}?)(?:\s+in\s+(?P<place>[A-Z][A-Za-z -]{1,55}?))?\s+(?:fell|rose|increased|decreased|declined|grew|was|were|stood|reached)\b',re.I)
PERIOD=re.compile(r'\b(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+quarter\s+\d{4}\b',re.I)

def metric_valid(value):
    return bool(re.search(r'[A-Za-z]{2,}',value)) and not bool(mentions(value,'')) and not bool(re.fullmatch(r'[\d\s.,%$+\-]+(?:\s*(?:million|billion|trillion|thousand))?',value,re.I))

def rules(candidate,dates=(), *, shared_heading=None, chunk_text=None):
    text=candidate.get('paragraph') or candidate.get('context') or ''
    out={}
    def add(field,value,quote,method='deterministic_span'):
        out[field]={'value':value,'quote':quote,'status':'unreviewed_proposal','method':method}
    m=SUBJECT.match(text)
    # Avoid applying one subject to a paragraph with multiple sentences/clauses.
    if m and not re.search(r'[.!?]\s+[A-Z]|;|\b(?:while|whereas|but|respectively)\b',text):
        metric=m['metric'].strip()
        if metric_valid(metric): add('metric',metric,text)
        place=m['place']
        if place and place[0].isupper(): add('geography',place.strip(),text)
    periods=list(dict.fromkeys(PERIOD.findall(text)))
    if len(periods)==1: add('observation_period',periods[0],text)
    # A page may contain multiple releases. Preserve all hints but never pick one arbitrarily.
    elif not periods and re.search(r'\bthis quarter\b',text,re.I):
        obs=[d for d in dates if d.get('kind')=='observation' and d.get('raw') and d.get('basis')]
        unique={d['raw'].casefold():d for d in obs}
        if len(unique)==1:
            d=next(iter(unique.values()))
            if PERIOD.fullmatch(d['raw']) and d['raw'] in d['basis']:
                add('observation_period',d['raw'],d['basis'],'document_reference_period_hint')
    # A colon-led subject may govern immediately following directional lines.
    if shared_heading:
        h=re.match(r'In the (?P<period>[A-Za-z]+ quarter \d{4}), the (?P<metric>[^:\n]+?) in (?P<place>[^:\n]+):$',shared_heading,re.I)
        if h:
            for field in ('metric','geography','observation_period'):
                group={'metric':'metric','geography':'place','observation_period':'period'}[field]
                add(field,h[group],shared_heading,'shared_heading_hint')
            if candidate.get('role_hint')=='change':
                relative=re.search(r'compared with (?:one year|five years|\d+ years?) earlier',text,re.I)
                if relative:add('comparison_period',relative.group(0),text)
    # Match a single explicit chart subject and current median label; do not
    # transfer context to arbitrary measurements elsewhere in the chunk.
    if chunk_text and re.match(r'Current median (?:price|value):',text,re.I):
        h=re.search(r'(?im)^The chart below shows the (?P<metric>median [^\n:]+?) in (?P<place>[^\n]+?) over the past (?P<history>\d+ years) to (?P<date>\d{1,2} [A-Za-z]+ \d{4})',chunk_text)
        if h:
            add('metric',h['metric'],h.group(0),'chart_subject_hint')
            add('geography',h['place'],h.group(0),'chart_subject_hint')
            add('historical_coverage',h['history'],h.group(0),'chart_subject_hint')
            add('reference_date',h['date'],h.group(0),'chart_endpoint_hint')
            w=re.search(r'(?i)median sale price over the (\d+ months) prior\s+to each date on the chart',chunk_text)
            if w:add('observation_window',w[1],w.group(0),'methodology_hint')
    if candidate.get('currency') and candidate.get('raw') in text:
        # Explicit currency already recognized by measurement parser; retain original span.
        add('currency',candidate['currency'],candidate['raw'],'explicit_currency_normalization')
    return out
