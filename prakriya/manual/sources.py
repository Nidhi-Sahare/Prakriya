"""Resolve source references against processed project manual pages."""
from prakriya.manual.schemas import ManualContent
from prakriya.schemas import SourcePage


def source_index(documents: list[ManualContent]) -> dict[tuple[str, int], set[str]]:
    return {(doc.file_id, page.page): {diagram.id for diagram in page.diagrams}
            for doc in documents for page in doc.pages}


def has_source(index: dict[tuple[str, int], set[str]], ref: SourcePage) -> bool:
    diagrams = index.get((ref.file_id, ref.page))
    return diagrams is not None and (ref.diagram_id is None or ref.diagram_id in diagrams)
