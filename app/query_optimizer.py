"""Bounded query construction; metadata heuristics, not entity recognition."""
import re
import unicodedata

_STOP=set('the a an of in for on at to with and about please find investigate analyze analyse determine identify provide information regarding'.split())
# Keep negation, dates, units, identifiers and punctuation within terms.

def clean(text):
    text=unicodedata.normalize('NFC',str(text or ''))
    text=re.split(r'\bsource\s*:',text,maxsplit=1,flags=re.I)[0]
    return ' '.join(text.split())

def words(text):
    return re.findall(r'[^\W_]+(?:[-./%][^\W_]+)*%?',clean(text),re.UNICODE)

def key(text):
    return ' '.join(w.casefold() for w in words(text))

def compact(*parts):
    seen=set(); out=[]
    for part in parts:
        for w in words(part):
            k=w.casefold()
            if k in _STOP or k in seen:continue
            seen.add(k);out.append(w)
    return ' '.join(out)[:300].rsplit(' ',1)[0] if len(' '.join(out))>300 else ' '.join(out)

def variants(topic, location=None, requirement='', proposed=''):
    anchor=compact(topic,location)
    # Model suggestions may shorten the topic but must preserve explicit location
    # and capitalized tokens from the user input. This is only a heuristic.
    required={w.casefold() for w in words(location)} | {w.casefold() for w in words(topic)[1:] if w[0].isupper() or any(c.isdigit() for c in w)}
    p=clean(proposed)
    valid=p and len(words(p))<=14 and required<=set(key(p).split()) and bool((set(key(p).split()) & set(key(anchor).split())) - required or set(key(p).split()) & set(key(requirement).split()))
    req=compact(re.sub(r"\b[^\W\d_]+:[^\W\d_]+\b", "", clean(requirement)))
    candidates=[p if valid else compact(anchor,req),compact(anchor,req),anchor,compact(req,location,topic)]
    out=[]; seen=set()
    for q in candidates:
        k=key(q)
        if k and k not in seen:out.append(q);seen.add(k)
    return out[:3]

def followup_keywords(topic, requirement, proposed=""):
    """Keep the approved subject; remove only internal search-control wording."""
    generic = {"additional independent original evidence", "published evidence",
               "additional independent original evidence records methodology"}
    p = clean(proposed)
    if p.casefold() in generic:
        p = ""
    filler = set("what which how have has is are does did been be".split())
    req = " ".join(w for w in words(requirement) if w.casefold() not in filler)
    return compact(topic, req, p)
