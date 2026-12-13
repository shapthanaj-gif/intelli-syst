from app.processors import process_html
from app.schemas import ExtractionMetadata


def test_embedded_data_in_html_pipeline():
    body = b"""
    <html>
    <main>
    <h1>Residential property statistics</h1>
    <p>Historical residential property prices.</p>
    </main>
    <script type="application/json" id="chart">
    {"years":[2024,2025],"prices":[745900,810000]}
    </script>
    </html>
    """

    result = process_html(
        body, "https://example.com/research"
    )

    assert result["embedded_data"][0]["data"]["prices"] == [
        745900, 810000
    ]


def test_embedded_metadata_serialization():
    metadata = ExtractionMetadata(
        extraction_method="beautifulsoup",
        extraction_status="success",
        retrieved_at="2026-12-06T10:00:00Z",
        embedded_data=[
            {
                "data": {"price": 745900},
                "verification_status": "unverified"
            }
        ]
    )

    result = metadata.model_dump()

    assert result["embedded_data"][0]["data"]["price"] == 745900


def test_restricted_page_embedded_data():
    body = b"""
    <html>
    <head><title>Access Denied</title></head>
    <body>
    <script type="application/json">
    {"price":745900}
    </script>
    </body>
    </html>
    """

    result = process_html(
        body, "https://example.com/restricted"
    )

    assert result["status"] == "restricted"
    assert not result.get("embedded_data")
