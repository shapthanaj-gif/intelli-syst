from app.svg_data import extract_svg_data


SVG = b"""
<svg id="price-chart" viewBox="0 0 500 300">
    <title>Residential property prices</title>
    <desc>Median house prices in AUD</desc>
    <text x="10" y="20">2024</text>
    <text x="20" y="40">745900</text>
    <text x="30" y="60">2025</text>
    <text x="40" y="80">810000</text>
</svg>
"""


def test_svg_extraction():
    assert len(extract_svg_data(SVG)) == 1


def test_svg_title():
    result = extract_svg_data(SVG)[0]

    assert result["titles"] == [
        "Residential property prices"
    ]


def test_svg_description():
    result = extract_svg_data(SVG)[0]

    assert result["descriptions"] == [
        "Median house prices in AUD"
    ]


def test_svg_numeric_text():
    result = extract_svg_data(SVG)[0]

    labels = [
        item["text"] for item in result["labels"]
    ]

    assert "745900" in labels
    assert "810000" in labels


def test_svg_coordinates():
    result = extract_svg_data(SVG)[0]

    assert result["labels"][0]["x"] == "10"
    assert result["labels"][0]["y"] == "20"


def test_svg_identity():
    result = extract_svg_data(SVG)[0]

    assert result["svg_id"] == "price-chart"


def test_svg_viewbox():
    result = extract_svg_data(SVG)[0]

    assert result["view_box"] == "0 0 500 300"


def test_empty_svg():
    assert not extract_svg_data(
        b"<svg><path d='M 10 20'/></svg>"
    )


def test_no_svg():
    assert not extract_svg_data(
        b"<p>Research article</p>"
    )


def test_no_inferred_relationships():
    result = extract_svg_data(SVG)[0]

    assert result["numeric_relationships_verified"] is False
    assert result["verification_status"] == "unverified"


def test_svg_limit():
    assert len(extract_svg_data(SVG * 40)) == 20


def test_nested_text():
    result = extract_svg_data(
        b"<svg><text><tspan>Median price</tspan>"
        b"</text></svg>"
    )

    assert result[0]["labels"][0]["text"] == "Median price"
