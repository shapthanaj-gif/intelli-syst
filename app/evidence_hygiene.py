"""Conservative evidence hygiene; source text and offsets remain unchanged."""
import re

def metadata_only(text):
    text = text.strip()
    if not text:
        return True
    if re.fullmatch(r"[{},\\[\\]\\s]+", text):
        return True
    return bool(re.fullmatch(
        r'\s*"?(?:@type|@context|@id|name|addressRegion|addressLocality|addressCountry|url|identifier)"?\s*:\s*"(?:[^"\\\\]|\\\\.)*"\s*,?\s*',
        text, re.I
    ))

def substantive_lines(text):
    return [line for line in text.splitlines() if not metadata_only(line)]
