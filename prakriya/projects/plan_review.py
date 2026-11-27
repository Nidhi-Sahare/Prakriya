"""Validate editable drafts against the engine and their project documents."""
from prakriya.manual.schemas import ManualContent
from prakriya.manual.sources import has_source, source_index
from prakriya.manual.validator import validate_plan
from prakriya.schemas import AssemblyPlan, Hardware, Part, PlanIssue, Severity


def project_plan_issues(plan: AssemblyPlan, documents: list[ManualContent]) -> list[PlanIssue]:
    issues = validate_plan(plan)
    index = source_index(documents)
    seen_steps = set()
    for item in [plan, *plan.parts, *plan.hardware, *plan.tools, *plan.steps]:
        sid = getattr(item, "step_id", None)
        for ref in item.source_refs:
            if not has_source(index, ref):
                issues.append(PlanIssue(severity=Severity.BLOCKING, step_id=sid, code="invalid_source_reference",
                                        message=f"Unknown manual page or diagram for file {ref.file_id}, page {ref.page}."))
        if sid is not None:
            if any(prerequisite not in seen_steps for prerequisite in item.prerequisites):
                issues.append(PlanIssue(severity=Severity.BLOCKING, step_id=sid, code="prerequisite_order",
                                        message="Move prerequisites before their dependent step."))
            seen_steps.add(sid)
        if isinstance(item, (Part, Hardware)):
            for uncertainty in item.uncertainty:
                issues.append(PlanIssue(severity=uncertainty.severity, code="component_uncertainty",
                                        message=f"{item.id} ({uncertainty.field}): {uncertainty.reason}"))
    for label, entries in (("part", plan.parts), ("hardware", plan.hardware), ("tool", plan.tools)):
        names = [item.name.casefold() if label == "tool" else item.id for item in entries]
        if len(set(names)) != len(names):
            issues.append(PlanIssue(severity=Severity.BLOCKING, code=f"duplicate_{label}",
                                    message=f"Duplicate {label} identifiers must be resolved."))
    for issue in issues:
        if issue.code in {"unknown_part", "unknown_hardware", "unknown_tool"}:
            issue.severity = Severity.BLOCKING
    return issues
