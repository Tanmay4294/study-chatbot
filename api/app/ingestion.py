from itertools import groupby
from pathlib import Path
from functools import lru_cache
import pymupdf
from docx import Document
from docx.text.paragraph import Paragraph
import tiktoken


def decode_text(data: bytes) -> str:
    """Decode plain text from UTF-8, UTF-16 (with BOM), or Windows-1252/Latin-1."""
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16")
    if b"\0" in data:
        raise ValueError("Binary file contains null bytes")
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("cp1252", errors="replace")


def blocks(path):
    suffix = Path(path).suffix
    if suffix == ".pdf":
        with pymupdf.open(path) as pdf:
            for n, page in enumerate(pdf, 1):
                parts = [
                    b
                    for b in page.get_text("blocks", sort=True)
                    if b[6] == 0 and b[4].strip()
                ]
                short = sum(len(b[4].strip()) for b in parts) < 30
                if not parts:
                    yield {"page": n, "text": "", "needs_ocr": True}
                for b in parts:
                    yield {
                        "page": n,
                        "bbox": list(b[:4]),
                        "text": b[4],
                        "needs_ocr": short,
                    }
    elif suffix == ".docx":
        chapter = section = None
        for index, item in enumerate(Document(path).iter_inner_content()):
            if isinstance(item, Paragraph):
                style = item.style.name if item.style else ""
                if style.startswith("Heading"):
                    section = item.text
                    if style == "Heading 1":
                        chapter = section
                yield dict(text=item.text, para=index, chapter=chapter, section=section)
            else:
                for row, cells in enumerate(item.rows):
                    yield dict(
                        text=" | ".join(c.text for c in cells.cells),
                        table=index,
                        row=row,
                        chapter=chapter,
                        section=section,
                    )
    else:
        text = decode_text(Path(path).read_bytes())
        for n, line in enumerate(text.splitlines(), 1):
            yield dict(text=line, lines=[n, n])


@lru_cache
def encoding():
    return tiktoken.get_encoding("cl100k_base")


def chunks(units, budget=400, overlap=60):
    enc = encoding()
    for _, group in groupby(
        units, lambda b: (b.get("page"), b.get("chapter"), b.get("section"))
    ):
        tokens, locations = [], []
        for unit in group:
            ids = enc.encode_ordinary(unit["text"] + "\n")
            tokens.extend(ids)
            locations.extend([unit] * len(ids))
        start = 0
        while start < len(tokens):
            end = min(start + budget, len(tokens))
            # Keep token windows on UTF-8 character boundaries.
            while (
                end < len(tokens)
                and enc.decode_single_token_bytes(tokens[end])[0] & 0xC0 == 0x80
            ):
                end -= 1
            members = [
                x for _, g in groupby(locations[start:end], id) for x in [next(g)]
            ]
            first, last = members[0], members[-1]
            locator = {k: first[k] for k in ("page", "needs_ocr") if k in first}
            locator["bboxes"] = [
                box
                for u in members
                for box in u.get("word_bboxes", [u["bbox"]] if "bbox" in u else [])
            ]
            locator["units"] = [
                {k: u[k] for k in ("para", "table", "row", "lines") if k in u}
                for u in members
            ]
            if "lines" in first:
                locator["lines"] = [first["lines"][0], last["lines"][1]]
            text = enc.decode(tokens[start:end])
            if text.strip():
                yield dict(
                    text=text,
                    locator=locator,
                    chapter=first.get("chapter"),
                    section=first.get("section"),
                )
            if end == len(tokens):
                break
            start = max(start + 1, end - overlap)
            while enc.decode_single_token_bytes(tokens[start])[0] & 0xC0 == 0x80:
                start += 1
