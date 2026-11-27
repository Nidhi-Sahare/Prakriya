"""Ollama's structured extraction schema, built from the product schema."""
from pydantic import Field

from prakriya.schemas import Hardware, Part, SourcePage, Step, Strict, Tool, Uncertainty
from prakriya.vocab import ACTION_VERBS


class Extraction(Strict):
    product: str = ""
    source_refs: list[SourcePage] = Field(default_factory=list)
    parts: list[Part] = Field(default_factory=list)
    hardware: list[Hardware] = Field(default_factory=list)
    tools: list[Tool] = Field(default_factory=list)
    steps: list[Step] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    uncertainty: list[Uncertainty] = Field(default_factory=list)


def extraction_schema() -> dict:
    schema = Extraction.model_json_schema()
    action = schema["$defs"]["ExpectedAction"]["properties"]
    action["verb"]["enum"] = list(ACTION_VERBS)
    action["alternatives"]["items"]["enum"] = list(ACTION_VERBS)
    return schema
