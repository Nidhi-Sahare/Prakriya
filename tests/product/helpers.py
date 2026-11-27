"""Shared builders for assembly tests. All observations are SIMULATED."""
from __future__ import annotations

from prakriya.assembly import AssemblyEngine, EngineConfig
from prakriya.assembly.simulation import Timeline
from prakriya.schemas import AssemblyPlan, ExpectedAction, Part, Step


def ea(verb, optional=False, alternatives=(), min_occurrences=1):
    return ExpectedAction(verb=verb, optional=optional, alternatives=list(alternatives),
                          min_occurrences=min_occurrences)


def step(i, *actions, instruction=None, **kw):
    acts = [a if isinstance(a, ExpectedAction) else ea(a) for a in actions]
    base = dict(step_id=i, instruction=instruction or f"Do step {i}.", expected_actions=acts,
                source_pages=[i], parts=["A"])
    base.update(kw)
    return Step(**base)


def plan(*steps, **kw):
    return AssemblyPlan(plan_id="test", product="Test shelf", parts=[Part(id="A", name="panel")],
                        steps=list(steps), **kw)


def basic_plan():
    """1: pick up then align (ordered); 2: attach; 3: flip (prereq chain)."""
    return plan(step(1, "pick up", "align", instruction="Pick up the panel and align it."),
                step(2, "attach", prerequisites=[1], instruction="Attach the panel."),
                step(3, "flip", prerequisites=[2], instruction="Flip the shelf."))


def started(p=None, **cfg):
    e = AssemblyEngine(p or basic_plan(), EngineConfig(**cfg))
    e.start()
    return e


def feed(engine, tl):
    return engine.observe_many(tl.drain())


def decisions(outcomes):
    return [o.decision for o in outcomes]


def guidance_kinds(outcomes):
    return [o.guidance.kind.value for o in outcomes if o.guidance]


def tl():
    return Timeline()
