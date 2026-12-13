import json
from bs4 import BeautifulSoup


def extract_embedded_data(body):
    soup = BeautifulSoup(body, "html.parser")

    records = []

    for index, script in enumerate(
        soup.find_all("script"), 1
    ):
        script_type = (
            script.get("type") or ""
        ).lower().strip()

        if script_type not in (
            "application/json",
            "application/ld+json"
        ):
            continue

        raw = script.string or script.get_text()

        if not raw or len(raw) > 2_000_000:
            continue

        try:
            data = json.loads(raw)
        except (ValueError, RecursionError):
            continue

        if not isinstance(data, (dict, list)):
            continue

        records.append({
            "script_index": index,
            "script_id": script.get("id"),
            "content_type": script_type,
            "data": data,
            "extraction_method": "embedded_json",
            "verification_status": "unverified"
        })

        if len(records) >= 20:
            break

    return records
