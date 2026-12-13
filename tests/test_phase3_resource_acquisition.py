from app.resource_acquisition import select_resources


def test_select_pdf():
    resources = [
        {"url": "https://example.com/report.pdf"}
    ]

    assert len(select_resources(
        resources, "https://example.com"
    )) == 1


def test_select_structured_data():
    resources = [
        {"url": "https://example.com/data.csv"},
        {"url": "https://example.com/data.xlsx"},
        {"url": "https://example.com/data.json"}
    ]

    assert len(select_resources(
        resources, "https://example.com"
    )) == 3


def test_duplicate_resources():
    resources = [
        {"url": "https://example.com/report.pdf"},
        {"url": "https://example.com/report.pdf"}
    ]

    assert len(select_resources(
        resources, "https://example.com"
    )) == 1


def test_resource_limit():
    resources = [
        {"url": f"https://example.com/{i}.pdf"}
        for i in range(20)
    ]

    assert len(select_resources(
        resources, "https://example.com", limit=5
    )) == 5


def test_unsupported_resource():
    resources = [
        {"url": "https://example.com/image.png"}
    ]

    assert not select_resources(
        resources, "https://example.com"
    )


def test_invalid_protocol():
    resources = [
        {"url": "file:///private/report.pdf"}
    ]

    assert not select_resources(
        resources, "https://example.com"
    )


def test_credentials_rejected():
    resources = [
        {"url": "https://user:pass@example.com/report.pdf"}
    ]

    assert not select_resources(
        resources, "https://example.com"
    )


def test_resource_provenance():
    resources = [
        {"url": "https://example.com/report.pdf"}
    ]

    selected = select_resources(
        resources, "https://example.com/article"
    )

    assert selected[0]["parent_url"] == (
        "https://example.com/article"
    )
