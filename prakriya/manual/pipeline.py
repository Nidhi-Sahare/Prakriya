"""Turn a validated manual file into sourced page text and separately stored visuals."""
import uuid
from dataclasses import dataclass

from prakriya.manual.image import open_image, render_image
from prakriya.manual.ocr import OCR
from prakriya.manual.pdf import RawPage, read_pdf
from prakriya.manual.schemas import Diagram, ManualContent, PageContent


@dataclass(frozen=True)
class DocumentProcessor:
    ocr: OCR
    max_pages: int = 40
    ocr_min_characters: int = 25

    def cache_key(self) -> str:
        return f"1:{self.max_pages}:{self.ocr_min_characters}:{self.ocr.cache_key()}"

    def validate(self, data: bytes, media_type: str) -> None:
        if media_type == "application/pdf":
            read_pdf(data, self.max_pages, inspect_only=True)
        else:
            open_image(data, ("PNG",) if media_type == "image/png" else ("JPEG",))

    def process(self, file_id: str, filename: str, media_type: str,
                data: bytes) -> tuple[ManualContent, dict[str, bytes]]:
        if media_type == "application/pdf":
            raw_pages = read_pdf(data, self.max_pages)
        else:
            image = open_image(data, ("PNG",) if media_type == "image/png" else ("JPEG",))
            raw_pages = [RawPage(1, "", render_image(image), [], [])]
        pages, assets = [], {}
        for raw in raw_pages:
            status, ocr_text = "not_needed", ""
            if media_type != "application/pdf" or sum(ch.isalnum() for ch in raw.text) < self.ocr_min_characters:
                ocr_text, status = self.ocr.read(raw.render)
            diagrams = []
            visuals = [("page_render", raw.render), *(("embedded_image", img) for img in raw.images)]
            for index, (kind, binary) in enumerate(visuals):
                asset_id = uuid.uuid5(uuid.UUID(file_id), f"{raw.number}:{kind}:{index}").hex
                diagrams.append(Diagram(id=asset_id, kind=kind))
                assets[asset_id] = binary
            pages.append(PageContent(page=raw.number, pdf_text=raw.text, ocr_text=ocr_text, ocr_status=status,
                                     diagrams=diagrams, warnings=raw.warnings))
        return ManualContent(file_id=file_id, filename=filename, pages=pages), assets
