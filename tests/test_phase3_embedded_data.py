from app.embedded_data import extract_embedded_data


def test_json_ld():
    html = b"""
    <script type="application/ld+json">
    {"name":"Property report","price":745900}
    </script>
    """

    result = extract_embedded_data(html)

    assert result[0]["data"]["price"] == 745900


def test_chart_dataset():
    html = b"""
    <script type="application/json" id="chart">
    {"years":[2024,2025],"prices":[745900,810000]}
    </script>
    """

    result = extract_embedded_data(html)

    assert result[0]["data"]["prices"] == [
        745900, 810000
    ]


def test_invalid_json():
    html = b"""
    <script type="application/json">
    invalid data
    </script>
    """

    assert extract_embedded_data(html) == []


def test_no_embedded_data():
    assert extract_embedded_data(
        b"<p>Research article</p>"
    ) == []


def test_javascript_not_executed():
    html = b"<script>alert('test')</script>"

    assert extract_embedded_data(html) == []


def test_embedded_array():
    html = b"""
    <script type="application/json">
    [{"year":2025,"price":810000}]
    </script>
    """

    result = extract_embedded_data(html)

    assert result[0]["data"][0]["price"] == 810000


def test_record_limit():
    html = (
        '<script type="application/json">'
        '{"value":100}</script>'
    ) * 30

    assert len(extract_embedded_data(html)) == 20


def test_unverified_status():
    html = b"""
    <script type="application/json">
    {"price":100}
    </script>
    """

    result = extract_embedded_data(html)

    assert result[0]["verification_status"] == "unverified"
