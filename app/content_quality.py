"""Conservative content quality assessment for Phase 3."""

import re
from collections import Counter

BLOCK_PATTERNS = (
    r"access denied",
    r"verify you are human",
    r"checking your browser",
    r"enable javascript to continue",
    r"you have been blocked",
    r"captcha verification",
    r"403 forbidden",
    r"just a moment",
)

NOISE_PATTERNS = (
    r"home",
    r"menu",
    r"search",
    r"login",
    r"sign in",
    r"subscribe",
    r"loading[. ]*",
    r"back to top",
    r"accept cookies",
    r"all rights reserved",
    r"skip to main content",
)


def assess_content(text, content_type="webpage"):
    text = (text or "").strip()

    lines = [
        line.strip()
        for line in text.splitlines()
        if line.strip()
    ]

    words = re.findall(r"\b\w+\b", text)
    word_count = len(words)

    noise_lines = [
        line for line in lines
        if any(
            re.fullmatch(pattern, line, re.I)
            for pattern in NOISE_PATTERNS
        )
    ]

    meaningful_lines = [
        line for line in lines
        if line not in noise_lines
    ]

    meaningful_text = "\n".join(meaningful_lines)

    noise_ratio = len(noise_lines) / max(1, len(lines))

    repeated = Counter(
        line.casefold() for line in meaningful_lines
    )

    repetition_ratio = (
        sum(n - 1 for n in repeated.values())
        / max(1, len(meaningful_lines))
    )

    blocked = (
        len(text) < 1500
        and any(
            re.search(pattern, text, re.I)
            for pattern in BLOCK_PATTERNS
        )
    )

    numeric_context = bool(
        re.search(r"\d", meaningful_text)
        and re.search(r"[^\W\d_]", meaningful_text)
    )

    structured = content_type == "api" and bool(
        re.search(r"[:|=]", meaningful_text)
    )

    reasons = []

    if not meaningful_text:
        reasons.append("empty_or_navigation_only")

    if blocked:
        reasons.append("possible_access_challenge")

    if noise_ratio >= 0.7:
        reasons.append("excessive_navigation_noise")

    if repetition_ratio >= 0.7:
        reasons.append("high_repetition")

    if len(meaningful_text) < 100:
        reasons.append("short_content")

    if not meaningful_text or blocked:
        classification = "inadequate"

    elif (
        len(meaningful_text) >= 500
        and noise_ratio < 0.5
        and repetition_ratio < 0.7
    ):
        classification = "substantial"

    elif numeric_context or structured:
        classification = "short_structured_candidate"

    else:
        classification = "partial"

    score = min(1.0, len(meaningful_text) / 1000)

    score *= 1 - noise_ratio
    score *= 1 - repetition_ratio

    if blocked or not meaningful_text:
        score = 0.0

    return {
        "classification": classification,
        "score": round(score, 4),
        "characters": len(text),
        "meaningful_characters": len(meaningful_text),
        "word_count": word_count,
        "noise_ratio": round(noise_ratio, 4),
        "repetition_ratio": round(repetition_ratio, 4),
        "numeric_context": numeric_context,
        "structured_candidate": structured,
        "possible_access_challenge": blocked,
        "reasons": reasons,
    }


def prefer_extraction(old, new):
    """Compare extraction candidates conservatively."""
    old = old or ""
    new = new or ""

    oq = assess_content(old)
    nq = assess_content(new)

    if nq["classification"] == "inadequate":
        return False

    if oq["classification"] == "inadequate":
        return True

    def tokens(text):
        return Counter(
            re.findall(r"\w+(?:[.,]\d+)*", text.casefold())
        )

    old_tokens = tokens(old)
    new_tokens = tokens(new)

    retained = sum(
        (old_tokens & new_tokens).values()
    ) / max(1, sum(old_tokens.values()))

    numbers = r"\d+(?:[.,]\d+)*"

    old_numbers = Counter(re.findall(numbers, old))
    new_numbers = Counter(re.findall(numbers, new))

    if old_numbers - new_numbers:
        return False

    if retained < 0.95:
        return False

    old_useful = (
        oq["meaningful_characters"]
        * (1 - oq["noise_ratio"])
        * (1 - oq["repetition_ratio"])
    )

    new_useful = (
        nq["meaningful_characters"]
        * (1 - nq["noise_ratio"])
        * (1 - nq["repetition_ratio"])
    )

    return (
        new_useful > old_useful * 1.05
        and nq["noise_ratio"] <= oq["noise_ratio"] + 0.1
    )
