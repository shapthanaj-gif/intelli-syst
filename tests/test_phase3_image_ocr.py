import io

from PIL import Image, ImageDraw, ImageFont

from app.image_ocr import extract_image_text


def make_image(text=None, size=(1000, 300)):
    image = Image.new("RGB", size, "white")

    if text:
        draw = ImageDraw.Draw(image)

        font = ImageFont.truetype(
            "C:/Windows/Fonts/arial.ttf", 48
        )

        draw.multiline_text(
            (30, 30),
            text,
            fill="black",
            font=font,
            spacing=20
        )

    buffer = io.BytesIO()
    image.save(buffer, format="PNG")

    return buffer.getvalue()


def test_empty_image():
    assert extract_image_text(b"")[
        "error_type"
    ] == "empty_image"


def test_invalid_image():
    assert extract_image_text(b"invalid")[
        "error_type"
    ] == "invalid_image"


def test_small_image():
    result = extract_image_text(
        make_image(size=(10, 10))
    )

    assert result["error_type"] == "image_too_small"


def test_image_byte_limit():
    result = extract_image_text(
        b"x" * (11 * 1024 * 1024)
    )

    assert result["error_type"] == "image_size_limit"


def test_blank_image():
    result = extract_image_text(make_image())

    assert result["error_type"] == "no_readable_text"


def test_real_ocr():
    result = extract_image_text(
        make_image("Residential property prices")
    )

    assert result["status"] == "partial_success"
    assert "property" in result["text"].lower()


def test_numeric_preservation():
    result = extract_image_text(
        make_image("2024: 745900\n2025: 810000")
    )

    assert "745900" in result["text"]
    assert "810000" in result["text"]


def test_ocr_confidence():
    result = extract_image_text(
        make_image("Research statistics")
    )

    assert 0 <= result["mean_confidence"] <= 100
    assert result["words"]


def test_ocr_provenance():
    result = extract_image_text(
        make_image("Median house price")
    )

    assert result["extraction_method"] == "tesseract_ocr"
    assert result["verification_status"] == "unverified"


def test_no_invented_relationships():
    result = extract_image_text(
        make_image("2025 810000")
    )

    assert result["numeric_relationships_verified"] is False
