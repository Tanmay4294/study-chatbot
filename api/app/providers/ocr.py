from typing import Protocol
import pytesseract
from PIL import Image


class OCR(Protocol):
    def words(self, image: Image.Image) -> list[dict]: ...


class TesseractOCR:
    def words(self, image):
        data = pytesseract.image_to_data(
            image, output_type=pytesseract.Output.DICT, config="--psm 6"
        )
        words = []
        for i, text in enumerate(data["text"]):
            confidence = float(data["conf"][i])
            if text.strip() and confidence >= 0:
                x, y, w, h = (data[k][i] for k in ("left", "top", "width", "height"))
                words.append(
                    {
                        "text": text.strip(),
                        "bbox": [x, y, x + w, y + h],
                        "confidence": min(confidence / 100, 1),
                    }
                )
        return words


class FakeOCR:
    def __init__(self, words=None):
        self.result = words or [
            {"text": "uncertain", "bbox": [20, 20, 120, 50], "confidence": 0.4}
        ]

    def words(self, image):
        return [dict(w) for w in self.result]
