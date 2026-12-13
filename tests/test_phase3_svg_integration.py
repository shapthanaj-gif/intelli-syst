from app.processors import process_html
from app.schemas import ExtractionMetadata


URL = "https://example.com/property"

HTML = b"""
<html>
<head><title>Property research</title></head>
<body>
<main>
<h1>Residential property statistics</h1>
<p>Historical median house prices in Australia.</p>

<svg id="property-chart" viewBox="0 0 500 300">
    <title>Median house prices</title>
    <desc>Australian property market statistics</desc>
    <text x="10" y="20">2024</text>
    <text x="20" y="40">745900</text>
    <text x="30" y="60">2025</text>
    <text x="40" y="80">810000</text>
</svg>

</main>
</body>
</html>
"""


def test_svg_pipeline():
    result = process_html(HTML, URL)
    assert len(result["svg_data"]) == 1


def test_svg_numeric_preservation():
    result = process_html(HTML, URL)

    labels = [
        x["text"]
        for x in result["svg_data"][0]["labels"]
    ]

    assert "745900" in labels
    assert "810000" in labels


def test_svg_source_identity():
    result = process_html(HTML, URL)

    assert result["svg_data"][0]["svg_id"] == (
        "property-chart"
    )


def test_svg_metadata_serialization():
    result = process_html(HTML, URL)

    metadata = ExtractionMetadata(
        extraction_method="beautifulsoup",
        extraction_status="success",
        retrieved_at="2026-12-06T10:00:00Z",
        svg_data=result["svg_data"]
    )

    restored = ExtractionMetadata.model_validate_json(
        metadata.model_dump_json()
    )

    assert restored.svg_data == result["svg_data"]


def test_svg_no_invented_relationships():
    result = process_html(HTML, URL)

    assert result["svg_data"][0][
        "numeric_relationships_verified"
    ] is False


def test_no_svg_pipeline():
    result = process_html(
        b"<main><p>Research article.</p></main>",
        URL
    )

    assert result["svg_data"] == []


def test_restricted_svg():
    body = b"""
    <html>
    <head><title>Access Denied</title></head>
    <body>
    <svg><text>745900</text></svg>
    </body>
    </html>
    """

    result = process_html(body, URL)

    assert result["status"] == "restricted"
    assert not result.get("svg_data")


def test_svg_verification_status():
    result = process_html(HTML, URL)

    assert result["svg_data"][0][
        "verification_status"
    ] == "unverified"
