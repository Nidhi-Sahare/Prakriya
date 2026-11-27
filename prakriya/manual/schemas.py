"""Structured document content and visual provenance."""
from typing import Literal

from pydantic import Field

from prakriya.schemas import Strict


class Diagram(Strict):
    id: str
    kind: Literal["page_render", "embedded_image"]


class PageContent(Strict):
    page: int
    pdf_text: str = ""
    ocr_text: str = ""
    ocr_status: Literal["not_needed", "disabled", "unavailable", "failed", "empty", "extracted"]
    diagrams: list[Diagram]
    warnings: list[str] = Field(default_factory=list)


class ManualContent(Strict):
    file_id: str
    filename: str
    pages: list[PageContent]


class SourceInterpretation(Strict):
    file_id: str
    page: int
    model: str
    interpretation: str


class ManualAnalysis(Strict):
    status: Literal["not_requested", "not_configured", "plan_exists", "completed", "unavailable", "invalid_output"]
    message: str | None = None
    visual_interpretations: list[SourceInterpretation] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
