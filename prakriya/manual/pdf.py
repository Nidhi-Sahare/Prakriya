"""PDF validation, ordered text extraction, page rendering and embedded images."""
from dataclasses import dataclass
from threading import Lock

import pymupdf

from prakriya.manual.image import MAX_PIXELS, MAX_SIDE, open_image, render_image

_PDF_LOCK = Lock()
MAX_EMBEDDED = 6


@dataclass
class RawPage:
    number: int
    text: str
    render: bytes
    images: list[bytes]
    warnings: list[str]


def read_pdf(data: bytes, max_pages: int, *, inspect_only: bool = False) -> list[RawPage]:
    with _PDF_LOCK:
        return _read_pdf(data, max_pages, inspect_only)


def _read_pdf(data: bytes, max_pages: int, inspect_only: bool) -> list[RawPage]:
    try:
        with pymupdf.open(stream=data, filetype="pdf") as doc:
            if doc.needs_pass or doc.is_repaired or not 1 <= len(doc) <= max_pages:
                raise ValueError(f"PDF must be readable, unencrypted and contain 1 to {max_pages} pages.")
            pages = []
            for page in doc:
                if page.rect.is_empty:
                    raise ValueError("PDF contains an empty page rectangle.")
                if inspect_only:
                    continue
                scale = min(2.5, MAX_SIDE / max(page.rect.width, page.rect.height))
                rendered = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False).tobytes("jpeg")
                images, warnings = [], []
                refs = {}
                for img in page.get_images():
                    if img[0] and img[2] * img[3] <= MAX_PIXELS:
                        refs[img[0]] = None
                    elif img[0]:
                        warnings.append("An embedded image exceeds the pixel limit. Check the page render.")
                if len(refs) > MAX_EMBEDDED:
                    warnings.append("Embedded image limit reached. The page render contains the complete page.")
                for ref in list(refs)[:MAX_EMBEDDED]:
                    try:
                        asset = doc.extract_image(ref)
                        if asset:
                            images.append(render_image(open_image(asset["image"])))
                    except (ValueError, RuntimeError):
                        warnings.append("An embedded image could not be extracted. Check the page render.")
                pages.append(RawPage(page.number + 1, page.get_text(sort=True).strip(), rendered, images, warnings))
            return pages
    except (RuntimeError, OverflowError) as exc:
        raise ValueError("PDF could not be decoded.") from exc
