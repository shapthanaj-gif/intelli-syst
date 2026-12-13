from app.content_completeness import (
    inspect_content,
    assess_completeness
)


def test_table_detection():
    html = b"<table><tr><td>100</td></tr></table>"
    assert inspect_content(html)["tables"] == 1


def test_chart_detection():
    html = b"<canvas></canvas><svg></svg>"
    result = inspect_content(html)

    assert result["canvas"] == 1
    assert result["svg"] == 1


def test_attachment_detection():
    html = b'<a href="/report.pdf">Report</a>'
    assert inspect_content(html)["attachments"] == 1


def test_embedded_json_detection():
    html = b'<script type="application/json">{}</script>'
    assert inspect_content(html)["embedded_json"] == 1


def test_image_detection():
    html = b'<img src="/chart.png">'
    assert inspect_content(html)["images"] == 1


def test_iframe_detection():
    html = b'<iframe src="/dashboard"></iframe>'
    assert inspect_content(html)["iframes"] == 1


def test_pagination_detection():
    html = b'<a rel="next" href="?page=2">Next</a>'
    assert inspect_content(html)["pagination_links"] == 1


def test_missing_content_report():
    html = b"<p>Market report</p><canvas></canvas>"

    result = assess_completeness(
        html,
        {"text": "Market report", "sections": []}
    )

    assert result["status"] == "coverage_gaps_detected"
    assert not result["completeness_verified"]


def test_no_false_completeness_claim():
    result = assess_completeness(
        b"<p>Research content</p>",
        {"text": "Research content", "sections": []}
    )

    assert not result["completeness_verified"]


def test_html_processor_completeness_integration():
    from app.processors import process_html

    html = b"""
    <html>
        <main>
            <p>Median house price is $745900.</p>
            <canvas id="price-chart"></canvas>
            <img src="/statistics.png">
            <a href="/report.pdf">Market report</a>
        </main>
    </html>
    """

    result = process_html(
        html,
        "https://example.com"
    )

    coverage = result["completeness"]

    assert coverage["inventory"]["canvas"] == 1
    assert coverage["inventory"]["images"] == 1
    assert coverage["inventory"]["attachments"] == 1
    assert not coverage["completeness_verified"]


def test_html_processor_plain_text_inventory():
    from app.processors import process_html

    result = process_html(
        b"<main><p>Useful research observation.</p></main>",
        "https://example.com"
    )

    assert "completeness" in result
    assert result["completeness"]["inventory"]["paragraphs"] == 1


def test_html_processor_preserves_original_content():
    from app.processors import process_html

    result = process_html(
        b"<main><p>Median price: $745900.</p></main>",
        "https://example.com"
    )

    assert "745900" in result["text"]
    assert result["completeness"]["extracted_characters"] > 0
