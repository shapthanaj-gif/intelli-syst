from app.pagination import discover_pagination
from app.processors import process_html
from app.resource_acquisition import select_resources


PARENT = "https://example.com/research"


def discover(href):
    html = (
        f'<a rel="next" href="{href}">Next</a>'
    ).encode()

    return discover_pagination(html, PARENT)


def test_next_page():
    result = discover("?page=2")
    assert result[0]["url"] == PARENT + "?page=2"


def test_head_pagination():
    result = discover_pagination(
        b'<head><link rel="next" href="?page=2"></head>',
        PARENT
    )
    assert len(result) == 1


def test_relative_page():
    result = discover("/research/page/2")
    assert len(result) == 1


def test_cross_origin():
    assert not discover("https://other.example.com/page/2")


def test_sensitive_query():
    assert not discover("?page=2&token=secret")


def test_invalid_scheme():
    assert not discover("javascript:alert(1)")


def test_self_reference():
    assert not discover(PARENT)


def test_fragment_only():
    assert not discover("#next")


def test_duplicate_pages():
    html = b"""
    <a rel="next" href="?page=2">Next</a>
    <link rel="next" href="?page=2">
    """

    assert len(
        discover_pagination(html, PARENT)
    ) == 1


def test_pagination_limit():
    html = "".join(
        f'<a rel="next" href="?page={i}">Next</a>'
        for i in range(2, 20)
    ).encode()

    assert len(
        discover_pagination(html, PARENT, limit=5)
    ) == 5


def test_resource_selection():
    resources = discover("?page=2")

    selected = select_resources(resources, PARENT)

    assert len(selected) == 1
    assert selected[0]["kind"] == "pagination"


def test_processor_integration():
    html = b"""
    <html>
        <head>
            <link rel="next" href="?page=2">
        </head>
        <main>
            <h1>Property research</h1>
            <p>Historical property price statistics.</p>
        </main>
    </html>
    """

    result = process_html(html, PARENT)

    resources = [
        r
        for section in result["sections"]
        for r in section.get("resources", [])
    ]

    assert any(
        r["kind"] == "pagination"
        and r["url"] == PARENT + "?page=2"
        for r in resources
    )
