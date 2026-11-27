"""Soft validation of an AssemblyPlan: problems a human should look at before assembly starts.

Hard structural errors (duplicate ids, cycles) are rejected by the schema itself. Everything here is reported,
because LLM-extracted plans are expected to be imperfect and are reviewed by the user.
"""
from __future__ import annotations

from prakriya.schemas import AssemblyPlan, PlanIssue, Severity


def validate_plan(plan: AssemblyPlan) -> list[PlanIssue]:
    issues: list[PlanIssue] = []
    part_ids = {p.id for p in plan.parts}
    hw_ids = {h.id for h in plan.hardware}
    tool_names = {t.name.lower() for t in plan.tools}
    if not plan.steps:
        issues.append(PlanIssue(severity=Severity.BLOCKING, code="no_steps", message="The plan has no steps."))
    for s in plan.steps:
        sid = s.step_id
        for p in s.parts:
            if p not in part_ids:
                issues.append(PlanIssue(severity=Severity.WARNING, step_id=sid, code="unknown_part",
                                        message=f"Step {sid} mentions part '{p}', which is not in the parts list."))
        for h in s.hardware:
            if h not in hw_ids:
                issues.append(PlanIssue(severity=Severity.WARNING, step_id=sid, code="unknown_hardware",
                                        message=f"Step {sid} mentions hardware '{h}', which is not in the hardware list."))
        for t in s.tools:
            if t.lower() not in tool_names:
                issues.append(PlanIssue(severity=Severity.NOTE, step_id=sid, code="unknown_tool",
                                        message=f"Step {sid} uses tool '{t}', which is not in the tools list."))
        if not s.expected_actions:
            issues.append(PlanIssue(severity=Severity.WARNING, step_id=sid, code="no_expected_actions",
                                    message=f"Step {sid} has no expected actions, so it cannot be tracked by camera; "
                                            "the user will have to confirm it manually."))
        if not s.source_pages:
            issues.append(PlanIssue(severity=Severity.NOTE, step_id=sid, code="no_source_page",
                                    message=f"Step {sid} has no source page, so it cannot be checked against the manual."))
        for u in s.uncertainty:
            issues.append(PlanIssue(severity=u.severity, step_id=sid, code="step_uncertainty",
                                    message=f"Step {sid} ({u.field}): {u.reason}"))
    for u in plan.uncertainty:
        issues.append(PlanIssue(severity=u.severity, code="plan_uncertainty", message=f"{u.field}: {u.reason}"))
    return issues
