import io

from PIL import Image, ImageDraw, ImageFont

from app.detector import detect_source_type
from app.processors import route_and_extract
from app.resource_acquisition import select_resources
from app.schemas import ExtractionMetadata


PARENT = "https://example.com/research"
IMAGE = "https://example.com/statistics.png"


def make_image():
    image = Image.new("RGB", (1000, 300), "white")
    draw = ImageDraw.Draw(image)

    font = ImageFont.truetype(
        "C:/Windows/Fonts/arial.ttf", 48
    )

    draw.multiline_text(
        (30, 30),
        "2024: 745900\n2025: 810000",
        fill="black",
        font=font,
        spacing=20
    )

    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def test_image_resource_selection():
    resources = [{
        "url": IMAGE,
        "kind": "image",
        "label": "Property statistics"
    }]

    result = select_resources(resources, PARENT)

    assert len(result) == 1
    assert result[0]["parent_url"] == PARENT


def test_image_query_excluded():
    resources = [{
        "url": IMAGE + "?token=example",
        "kind": "image"
    }]

    assert not select_resources(resources, PARENT)


def test_png_detection():
    result = detect_source_type(
        make_image(), "image/png", IMAGE
    )

    assert result["detected_source_type"] == "image"


def test_image_magic_detection():
    result = detect_source_type(
        make_image(),
        "application/octet-stream",
        "https://example.com/resource"
    )

    assert result["detected_source_type"] == "image"


def test_image_router():
    result = route_and_extract(
        "image", make_image(), IMAGE
    )

    assert result["status"] == "partial_success"
    assert result["method"] == "tesseract_ocr"


def test_image_numeric_extraction():
    result = route_and_extract(
        "image", make_image(), IMAGE
    )

    assert "745900" in result["text"]
    assert "810000" in result["text"]


def test_image_no_browser_fallback():
    result = route_and_extract(
        "image", make_image(), IMAGE
    )

    assert result["needs_browser"] is False


def test_invalid_image_router():
    result = route_and_extract(
        "image", b"invalid", IMAGE
    )

    assert result["status"] == "failed"


def test_image_metadata_serialization():
    result = route_and_extract(
        "image", make_image(), IMAGE
    )

    metadata = ExtractionMetadata(
        extraction_method="tesseract_ocr",
        extraction_status="partial_success",
        retrieved_at="2026-12-06T10:00:00Z",
        image_ocr=result["image_ocr"]
    )

    restored = ExtractionMetadata.model_validate_json(
        metadata.model_dump_json()
    )

    assert restored.image_ocr == result["image_ocr"]


def test_ocr_unverified():
    result = route_and_extract(
        "image", make_image(), IMAGE
    )

    assert result["error_type"] == "ocr_unverified"

    assert result["image_ocr"][
        "verification_status"
    ] == "unverified"
