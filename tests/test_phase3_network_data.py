from types import SimpleNamespace
from app.network_data import NetworkDataCapture


def response(
    url="https://example.com/api/prices",
    status=200,
    method="GET",
    content_type="application/json",
    resource_type="xhr",
    headers=None
):
    return SimpleNamespace(
        url=url,
        status=status,
        headers={"content-type": content_type},
        request=SimpleNamespace(
            method=method,
            resource_type=resource_type,
            redirected_from=None,
            headers=headers or {}
        )
    )


def test_json_discovery():
    capture = NetworkDataCapture()
    capture.observe(response())
    assert len(capture.records) == 1


def test_duplicate_endpoint():
    capture = NetworkDataCapture()
    capture.observe(response())
    capture.observe(response())
    assert len(capture.records) == 1


def test_restricted_response():
    capture = NetworkDataCapture()
    capture.observe(response(status=403))
    assert not capture.records


def test_post_excluded():
    capture = NetworkDataCapture()
    capture.observe(response(method="POST"))
    assert not capture.records


def test_html_excluded():
    capture = NetworkDataCapture()
    capture.observe(response(content_type="text/html"))
    assert not capture.records


def test_authenticated_request_excluded():
    capture = NetworkDataCapture()
    capture.observe(response(
        headers={"authorization": "Bearer example"}
    ))
    assert not capture.records


def test_query_excluded():
    capture = NetworkDataCapture()
    capture.observe(response(
        url="https://example.com/api?token=example"
    ))
    assert not capture.records


def test_resource_limit():
    capture = NetworkDataCapture(max_records=3)

    for i in range(10):
        capture.observe(response(
            url=f"https://example.com/api/{i}"
        ))

    assert len(capture.records) == 3


def test_source_provenance():
    capture = NetworkDataCapture()
    capture.observe(response())

    record = capture.records[0]

    assert record["url"] == "https://example.com/api/prices"
    assert record["kind"] == "network_json"
    assert record["verification_status"] == "unverified"


def test_non_http_excluded():
    capture = NetworkDataCapture()
    capture.observe(response(
        url="file:///private/data.json"
    ))
    assert not capture.records
