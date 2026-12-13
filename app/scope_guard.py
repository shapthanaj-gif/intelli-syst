"""Conservative explicit calendar-year guard; not semantic scope validation."""
import re

def years(text):
    return set(re.findall(r"(?<!\d)(?:18|19|20|21)\d{2}(?!\d)", str(text or "")))

def request_scope(request):
    return " ".join(str(request.get(k) or "") for k in
                    ("topic", "location", "research_objective", "headings"))

def preserves_years(text, scope):
    return years(text) <= years(scope)

