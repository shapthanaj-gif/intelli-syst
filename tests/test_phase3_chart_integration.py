from app.processors import process_html
from app.schemas import ExtractionMetadata


HTML = b"""
<html>
<head><title>Property statistics</title></head>
<body>
<main>
<h1>Residential property prices</h1>
<p>Historical median house price statistics.</p>
<canvas id="price-chart"></canvas>
</main>

<script type="application/json" id="chart-config">
{
    "type": "line",
    "data": {
        "labels": ["2024", "2025"],
        "datasets": [
            {
                "label": "Median house price",
                "unit": "AUD",
                "data": [745900, 810000]
            }
        ]
    }
}
</script>
</body>
</html>
"""

URL = "https://example.com/property"


def test_chart_html_integration():
    result = process_html(HTML, URL)
    assert len(result["chart_data"]) == 1


def test_chart_values_preserved():
    result = process_html(HTML, URL)

    assert result["chart_data"][0]["points"] == [
        {"label": "2024", "value": 745900},
        {"label": "2025", "value": 810000}
    ]


def test_chart_units_preserved():
    result = process_html(HTML, URL)

    assert result["chart_data"][0]["unit"] == "AUD"


def test_chart_source_identity():
    result = process_html(HTML, URL)

    assert result["chart_data"][0]["script_id"] == (
        "chart-config"
    )


def test_chart_metadata_serialization():
    result = process_html(HTML, URL)

    metadata = ExtractionMetadata(
        extraction_method="beautifulsoup",
        extraction_status="success",
        retrieved_at="2026-12-06T10:00:00Z",
        chart_data=result["chart_data"]
    )

    restored = ExtractionMetadata.model_validate_json(
        metadata.model_dump_json()
    )

    assert restored.chart_data == result["chart_data"]


def test_no_chart():
    result = process_html(
        b"<html><main><p>Research article.</p></main></html>",
        URL
    )

    assert result["chart_data"] == []


def test_restricted_chart_page():
    body = b"""
    <html>
    <head><title>Access Denied</title></head>
    <body>Access restricted</body>
    </html>
    """

    result = process_html(body, URL)

    assert result["status"] == "restricted"
    assert not result.get("chart_data")


def test_chart_remains_unverified():
    result = process_html(HTML, URL)

    assert result["chart_data"][0][
        "verification_status"
    ] == "unverified"
