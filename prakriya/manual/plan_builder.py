"""Construct a sourced assembly draft from a structured extraction."""
from prakriya.manual.ollama import OllamaOutputError
from prakriya.manual.schemas import ManualContent
from prakriya.manual.sources import has_source, source_index
from prakriya.manual.structured import Extraction
from prakriya.manual.uncertainty import flag_uncertainty
from prakriya.schemas import AssemblyPlan, Step


def build_plan(project_id: str, product: str, candidate: Extraction, documents: list[ManualContent],
               model: str, vision_model: str | None, warnings: list[str]) -> AssemblyPlan:
    index = source_index(documents)
    flag_uncertainty(candidate, warnings)
    for item in [candidate, *candidate.parts, *candidate.hardware, *candidate.tools, *candidate.steps]:
        if any(not has_source(index, ref) for ref in item.source_refs):
            raise OllamaOutputError("The model referenced a page or diagram outside the processed manual.")
        if item is not candidate:
            item.source_pages = list(dict.fromkeys(ref.page for ref in item.source_refs))
        if isinstance(item, Step):
            item.user_verified = False
            item.diagram_reference = next((ref.diagram_id for ref in item.source_refs if ref.diagram_id), None)
    return AssemblyPlan(plan_id=project_id, extractor={"origin": "ollama", "model": model, "vision_model": vision_model},
                        **{**candidate.model_dump(), "product": candidate.product or product})
