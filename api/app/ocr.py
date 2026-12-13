import io
from pathlib import Path
import pymupdf
from PIL import Image, ImageOps
from app.providers.ocr import FakeOCR, TesseractOCR
from app.settings import settings

DPI = 250


def provider():
    if settings.ocr_provider == "fake":
        return FakeOCR()
    if settings.ocr_provider == "tesseract":
        return TesseractOCR()
    raise ValueError("Unknown OCR provider")


def render_page(path, page_number, ocr):
    if Path(path).suffix.lower() == ".pdf":
        with pymupdf.open(path) as pdf:
            page = pdf[page_number - 1]
            pix = page.get_pixmap(dpi=DPI, alpha=False)
            image = Image.open(io.BytesIO(pix.tobytes("png"))).convert("RGB")

            def to_points(box):
                r = pymupdf.Rect(
                    box[0] * page.rect.width / image.width,
                    box[1] * page.rect.height / image.height,
                    box[2] * page.rect.width / image.width,
                    box[3] * page.rect.height / image.height,
                )
                return list(r * page.derotation_matrix)

            words = [
                dict(
                    text=w["text"],
                    confidence=w["confidence"],
                    image_bbox=w["bbox"],
                    bbox=to_points(w["bbox"]),
                )
                for w in ocr.words(image)
            ]
    else:
        with Image.open(path) as original:
            image = ImageOps.exif_transpose(original).convert("RGB")
        words = [
            dict(
                text=w["text"],
                confidence=w["confidence"],
                image_bbox=w["bbox"],
                bbox=w["bbox"],
            )
            for w in ocr.words(image)
        ]
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue(), image.width, image.height, words


def lines_from_words(words):
    ordered = sorted(words, key=lambda w: (w["image_bbox"][1], w["image_bbox"][0]))
    lines = []
    for word in ordered:
        if not (
            word["corrected"] if word["corrected"] is not None else word["original"]
        ).strip():
            continue
        center = (word["image_bbox"][1] + word["image_bbox"][3]) / 2
        match = next(
            (
                line
                for line in reversed(lines)
                if abs(center - line["center"])
                <= max(6, (word["image_bbox"][3] - word["image_bbox"][1]) * 0.6)
            ),
            None,
        )
        if match is None:
            match = {"center": center, "words": []}
            lines.append(match)
        match["words"].append(word)
    out = []
    for line in lines:
        items = sorted(line["words"], key=lambda w: w["image_bbox"][0])
        boxes = [w["bbox"] for w in items]
        out.append(
            {
                "text": " ".join(
                    (
                        w["corrected"] if w["corrected"] is not None else w["original"]
                    ).strip()
                    for w in items
                ),
                "bbox": [
                    min(b[0] for b in boxes),
                    min(b[1] for b in boxes),
                    max(b[2] for b in boxes),
                    max(b[3] for b in boxes),
                ],
                "word_bboxes": boxes,
            }
        )
    return out


def highlighted_image(path, boxes):
    from PIL import ImageDraw

    with Image.open(path) as original:
        image = ImageOps.exif_transpose(original).convert("RGBA")
    overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    for box in boxes:
        draw.rectangle(box, fill=(255, 205, 0, 90))
    result = Image.alpha_composite(image, overlay)
    output = io.BytesIO()
    result.save(output, format="PNG")
    return output.getvalue()
