import pytest
from pydantic import ValidationError

from prakriya.manual.validator import validate_plan
from prakriya.schemas import (AssemblyPlan, ExpectedAction, Observation, Part, Hardware, Severity, Step,
                              Uncertainty)


def step(i, **kw):
    base = dict(step_id=i, instruction=f"Do thing {i}", source_pages=[i])
    base.update(kw)
    return Step(**base)


def plan(steps, **kw):
    return AssemblyPlan(plan_id="p1", steps=steps, **kw)


def test_valid_plan_roundtrip():
    p = plan([step(1, parts=["A", "B"], hardware=["H1"],
                   expected_actions=[ExpectedAction(verb="align"), ExpectedAction(verb="attach")]),
              step(2, prerequisites=[1])],
             parts=[Part(id="A"), Part(id="B")], hardware=[Hardware(id="H1", quantity=4)])
    again = AssemblyPlan.model_validate_json(p.model_dump_json())
    assert again == p
    assert again.step(2).prerequisites == [1]


def test_duplicate_missing_self_and_cycle_rejected():
    with pytest.raises(ValidationError):
        plan([step(1), step(1)])
    with pytest.raises(ValidationError):
        plan([step(1, prerequisites=[9])])
    with pytest.raises(ValidationError):
        plan([step(1, prerequisites=[1])])
    with pytest.raises(ValidationError):
        plan([step(1, prerequisites=[2]), step(2, prerequisites=[1])])


def test_unknown_verb_and_extra_fields_rejected():
    with pytest.raises(ValidationError):
        ExpectedAction(verb="hammer")
    with pytest.raises(ValidationError):
        ExpectedAction(verb="none")
    with pytest.raises(ValidationError):
        Step(step_id=1, instruction="x", surprise=True)
    with pytest.raises(ValidationError):
        Observation(t=0, verb="juggle", confidence=0.5)


def test_trackable_requires_actions_and_no_blocking_uncertainty():
    assert not step(1).trackable
    s = step(1, expected_actions=[ExpectedAction(verb="attach")])
    assert s.trackable
    s2 = step(1, expected_actions=[ExpectedAction(verb="attach")],
              uncertainty=[Uncertainty(field="parts", reason="diagram unreadable", severity=Severity.BLOCKING)])
    assert not s2.trackable


def test_validator_reports_content_problems():
    p = plan([step(1, parts=["Z"], hardware=["H9"], tools=["Allen key"], source_pages=[]),
              step(2, expected_actions=[ExpectedAction(verb="attach")], source_pages=[2])],
             parts=[Part(id="A")])
    codes = {(i.code, i.step_id) for i in validate_plan(p)}
    assert ("unknown_part", 1) in codes and ("unknown_hardware", 1) in codes and ("unknown_tool", 1) in codes
    assert ("no_expected_actions", 1) in codes and ("no_source_page", 1) in codes
    assert not any(c == "no_expected_actions" and s == 2 for c, s in codes)


def test_empty_plan_is_blocking():
    issues = validate_plan(plan([]))
    assert issues and issues[0].severity == Severity.BLOCKING
