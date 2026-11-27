"""Review flags for claims without evidence or explicit model decisions."""
from prakriya.manual.structured import Extraction
from prakriya.schemas import Severity, Step, Tool, Uncertainty


def flag_uncertainty(extraction: Extraction, warnings: list[str]) -> None:
    for tool in extraction.tools:
        if "required" not in tool.model_fields_set:
            extraction.uncertainty.append(Uncertainty(field="tools", reason=f"Verify whether '{tool.name}' is required.",
                                                      severity=Severity.BLOCKING))
    for item in [extraction, *extraction.parts, *extraction.hardware, *extraction.tools, *extraction.steps]:
        has_content = item is not extraction or bool(extraction.product or extraction.warnings)
        if not item.source_refs and has_content:
            if isinstance(item, Tool):
                extraction.uncertainty.append(Uncertainty(field="tools", reason=f"Tool '{item.name}' has no source.",
                                                          severity=Severity.BLOCKING))
            else:
                item.uncertainty.append(Uncertainty(field="source_refs", reason="The model supplied no source.",
                                                    severity=Severity.BLOCKING))
        if isinstance(item, Step) and len(item.expected_actions) > 1 and "actions_ordered" not in item.model_fields_set:
            item.uncertainty.append(Uncertainty(field="actions_ordered", reason="The model did not specify action order.",
                                                severity=Severity.BLOCKING))
    extraction.uncertainty.append(Uncertainty(field="ai_interpretation",
                                              reason="Check generated details against the manuals."))
    extraction.uncertainty.extend(Uncertainty(field="manual_coverage", reason=warning, severity=Severity.WARNING)
                                  for warning in warnings)
