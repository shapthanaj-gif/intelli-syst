"""Conservative evidence diagnostics; never infer independence or metric equivalence."""
import re
import unicodedata
from app.measurement_candidates import mentions

def normalize_provider(name):
    return ' '.join(unicodedata.normalize('NFKC', name).casefold().split()).rstrip(' .')

def known_groups(names):
    return {normalize_provider(n) for n in names if n and normalize_provider(n)}

def measurement_summary(text):
    return [{k:m.get(k) for k in ('raw','value','signed_value','unit','currency','role_hint','direction_quote')} for m in mentions(text,'',limit=12)]

def scope_differences(a,b):
    # Only explicit differences; missing fields never prove comparability.
    return [k for k in ('geography','observation_period','reference_date','observation_window','currency') if a.get(k) and b.get(k) and ' '.join(a[k].casefold().split()) != ' '.join(b[k].casefold().split())]
