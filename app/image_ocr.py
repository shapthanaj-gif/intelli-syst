import io
import threading
import warnings

import pytesseract

from PIL import Image, ImageOps


MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_PIXELS = 12_000_000
MAX_DIMENSION = 2500

OCR_SLOT = threading.BoundedSemaphore(1)


def failure(reason):
    return {
        "status": "failed",
        "error_type": reason,
        "text": "",
        "verification_status": "unverified"
    }


def extract_image_text(body, language="eng"):

    if not body:
        return failure("empty_image")

    if len(body) > MAX_IMAGE_BYTES:
        return failure("image_size_limit")

    if not OCR_SLOT.acquire(timeout=5):
        return failure("ocr_worker_busy")

    try:
        with warnings.catch_warnings():
            warnings.simplefilter(
                "error", Image.DecompressionBombWarning
            )

            with Image.open(io.BytesIO(body)) as source:

                if source.format not in (
                    "PNG", "JPEG", "WEBP",
                    "TIFF", "BMP", "GIF"
                ):
                    return failure("unsupported_image_format")

                width, height = source.size

                if width * height > MAX_PIXELS:
                    return failure("image_pixel_limit")

                if width < 20 or height < 20:
                    return failure("image_too_small")

                if getattr(source, "n_frames", 1) > 1:
                    return failure("multiframe_image_unsupported")

                image = ImageOps.exif_transpose(source)

                image = ImageOps.grayscale(image)

                image.thumbnail(
                    (MAX_DIMENSION, MAX_DIMENSION)
                )

                image = ImageOps.autocontrast(image)

                data = pytesseract.image_to_data(
                    image,
                    lang=language,
                    config="--psm 3",
                    output_type=pytesseract.Output.DICT,
                    timeout=15
                )

        words = []
        lines = {}

        for i, raw_text in enumerate(data["text"]):

            text = str(raw_text).strip()

            if not text:
                continue

            confidence = float(data["conf"][i])

            if not 0 <= confidence <= 100:
                continue

            word = {
                "text": text,
                "confidence": confidence,
                "left": data["left"][i],
                "top": data["top"][i],
                "width": data["width"][i],
                "height": data["height"][i]
            }

            words.append(word)

            key = (
                data["page_num"][i],
                data["block_num"][i],
                data["par_num"][i],
                data["line_num"][i]
            )

            lines.setdefault(key, []).append(text)

        text = "\n".join(
            " ".join(line)
            for line in lines.values()
        )

        if not text:
            return failure("no_readable_text")

        confidence = sum(
            w["confidence"] for w in words
        ) / len(words)

        return {
            "status": "partial_success",
            "text": text,
            "words": words,
            "mean_confidence": round(confidence, 2),
            "low_confidence_words": sum(
                w["confidence"] < 60 for w in words
            ),
            "original_width": width,
            "original_height": height,
            "processed_width": image.width,
            "processed_height": image.height,
            "language": language,
            "extraction_method": "tesseract_ocr",
            "verification_status": "unverified",
            "numeric_relationships_verified": False
        }

    except (
        Image.DecompressionBombError,
        Image.DecompressionBombWarning
    ):
        return failure("image_pixel_limit")

    except pytesseract.TesseractNotFoundError:
        return failure("tesseract_unavailable")

    except pytesseract.TesseractError:
        return failure("tesseract_error")

    except RuntimeError:
        return failure("ocr_runtime_error")

    except (OSError, ValueError):
        return failure("invalid_image")

    finally:
        OCR_SLOT.release()
