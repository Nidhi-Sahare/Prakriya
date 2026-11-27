"""Template-based guidance. Every message is built from the plan and the engine's actual decision; each carries a
machine-readable ``reason`` (why the engine said it) and the ``evidence`` it was based on.

Wording rules: hedge anything inferred from observation ("looks like", "I'm seeing"); never state that something is
physically correct or assembled; never criticise without sustained, confident evidence (the engine enforces that,
this module only words it).
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Optional, Sequence

from prakriya.assembly.matcher import required
from prakriya.schemas import AssemblyPlan, ExpectedAction, Step

_VERB_PHRASE = {
    "align": "align", "attach": "attach", "flip": "flip", "insert": "insert", "lay down": "lay down",
    "pick up": "pick up", "position": "position", "push": "push", "rotate": "rotate", "slide": "slide",
    "spin": "screw in", "tighten": "tighten",
}
_USES_HARDWARE = {"insert", "spin", "tighten"}


class GuidanceKind(str, Enum):
    INSTRUCTION = "instruction"
    ENCOURAGEMENT = "encouragement"
    ASK_CONFIRM = "ask_confirm"
    NEEDS_MANUAL_CONFIRM = "needs_manual_confirm"
    CORRECTION_ORDER = "correction_order"
    CORRECTION_LATER_STEP = "correction_later_step"
    CORRECTION_UNRELATED = "correction_unrelated"
    UNCLEAR = "unclear"
    REQUEST_VIEW = "request_view"
    STUCK = "stuck"
    FOCUS_SWITCH = "focus_switch"
    COMPLETION_REJECTED = "completion_rejected"
    SKIP_WARNING = "skip_warning"
    STEP_SKIPPED = "step_skipped"
    STEP_ADVANCED = "step_advanced"
    STEP_BACK = "step_back"
    PAUSED = "paused"
    RESUMED = "resumed"
    UNDONE = "undone"
    RESET = "reset"
    PLAN_COMPLETE = "plan_complete"


@dataclass(frozen=True)
class Guidance:
    kind: GuidanceKind
    message: str
    reason: str
    step_id: Optional[int] = None
    evidence: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["kind"] = self.kind.value
        return d


def _names(plan: AssemblyPlan, ids: Sequence[str], pool: str) -> str:
    table = {p.id: p.name for p in (plan.parts if pool == "parts" else plan.hardware)}
    out = []
    for i in ids:
        name = table.get(i, "")
        out.append(f"{name} ({i})" if name and name.lower() != i.lower() else (name or i))
    if len(out) <= 1:
        return "".join(out)
    return ", ".join(out[:-1]) + " and " + out[-1]


def action_phrase(plan: AssemblyPlan, step: Step, ea: ExpectedAction) -> str:
    verb = _VERB_PHRASE.get(ea.verb, ea.verb)
    if ea.verb in _USES_HARDWARE and step.hardware:
        obj = _names(plan, step.hardware, "hardware")
    else:
        obj = _names(plan, step.parts, "parts")
    base = f"{verb} {obj}".strip()
    n = required(step, step.expected_actions.index(ea))
    return f"{base} ({n} times)" if n > 1 else base


def observed_phrase(verb: str) -> str:
    return _VERB_PHRASE.get(verb, verb)


def remaining_phrases(plan: AssemblyPlan, step: Step, counts: Sequence[int]) -> list[str]:
    out = []
    for i, ea in enumerate(step.expected_actions):
        if not ea.optional and counts[i] < required(step, i):
            left = required(step, i) - counts[i]
            ph = action_phrase(plan, step, ea).split(" (")[0]
            out.append(f"{ph} ({left} more)" if required(step, i) > 1 else ph)
    return out


def instruction(plan: AssemblyPlan, step: Step, counts: Sequence[int], intro: str = "",
                kind: GuidanceKind = GuidanceKind.INSTRUCTION, reason: str = "instruction requested") -> Guidance:
    msg = f"{intro + ' ' if intro else ''}Step {step.step_id}. {step.instruction.strip()}"
    if step.warnings:
        msg += " Warning: " + " ".join(w.strip() for w in step.warnings)
    todo = remaining_phrases(plan, step, counts)
    if todo and len(step.expected_actions) > 0:
        msg += " Expected: " + "; ".join(todo) + "."
    return Guidance(kind, msg, reason, step.step_id, {"remaining": todo})


def encouragement(plan: AssemblyPlan, step: Step, counts: Sequence[int], verb: str, conf: float,
                  prefix: str = "") -> Guidance:
    todo = remaining_phrases(plan, step, counts)
    msg = f"{prefix + ' ' if prefix else ''}The observed action matches this step ({observed_phrase(verb)})."
    if todo:
        msg += f" Next: {todo[0]}."
    return Guidance(GuidanceKind.ENCOURAGEMENT, msg,
                    f"a sustained, confident '{verb}' counted toward an expected action", step.step_id,
                    {"verb": verb, "confidence": round(conf, 3), "remaining": todo})


def ask_confirm_appears_complete(step: Step) -> Guidance:
    return Guidance(GuidanceKind.ASK_CONFIRM,
                    f"This step appears to be finished. I can't check the result physically: is it done and "
                    f"secure? Say confirm to continue, or reject to keep working on step {step.step_id}.",
                    "all required expected actions were observed; physical completion is unverified", step.step_id)


def needs_manual_confirm(step: Step, why: str) -> Guidance:
    return Guidance(GuidanceKind.NEEDS_MANUAL_CONFIRM,
                    f"I can't judge step {step.step_id} from the camera. Tell me when you've finished it "
                    f"(confirm), or skip it.", why, step.step_id)


def correction_order(plan: AssemblyPlan, step: Step, matched: ExpectedAction, blocking: ExpectedAction,
                     verb: str) -> Guidance:
    msg = (f"The manual expects you to {action_phrase(plan, step, blocking).split(' (')[0]} before you "
           f"{action_phrase(plan, step, matched).split(' (')[0]}.")
    return Guidance(GuidanceKind.CORRECTION_ORDER, msg,
                    f"a sustained, confident '{verb}' matched an action that this step requires after "
                    f"'{blocking.verb}', which is not yet observed", step.step_id,
                    {"observed": verb, "expected_first": blocking.verb})


def correction_later_step(step: Step, later_id: int, verb: str) -> Guidance:
    return Guidance(GuidanceKind.CORRECTION_LATER_STEP,
                    f"You seem to be performing an action associated with a later step (step {later_id}). "
                    f"Let's finish step {step.step_id} first.",
                    f"a sustained, confident '{verb}' is not part of this step but is expected in step {later_id}",
                    step.step_id, {"observed": verb, "later_step": later_id})


def correction_unrelated(step: Step, verb: str) -> Guidance:
    return Guidance(GuidanceKind.CORRECTION_UNRELATED,
                    f"I'm seeing '{observed_phrase(verb)}', which isn't part of this step. If that's intentional, "
                    f"carry on. Otherwise check the instruction: {step.instruction.strip()}",
                    f"a sustained, confident '{verb}' is not an expected action of this step or any later step",
                    step.step_id, {"observed": verb})


def unclear(step: Step, seconds: float) -> Guidance:
    return Guidance(GuidanceKind.UNCLEAR,
                    "I couldn't confidently identify that action. Please continue or show me again.",
                    f"no usable observation for {seconds:.1f}s (low confidence, ambiguous or unnamed action)",
                    step.step_id, {"seconds": round(seconds, 2)})


def request_view(step: Step, seconds: float) -> Guidance:
    return Guidance(GuidanceKind.REQUEST_VIEW,
                    "I can't see you clearly. Please move so your upper body is in view.",
                    f"pose tracking quality below threshold for {seconds:.1f}s", step.step_id,
                    {"seconds": round(seconds, 2)})


def stuck(step: Step, seconds: float) -> Guidance:
    return Guidance(GuidanceKind.STUCK,
                    f"You've been on step {step.step_id} for a while without a matching action. "
                    f"Would you like me to explain it again? Say repeat.",
                    f"no credited action for {seconds:.0f}s", step.step_id, {"seconds": round(seconds, 1)})


def focus_switch(plan: AssemblyPlan, new_step: Step, counts: Sequence[int], verb: str, conf: float) -> Guidance:
    g = encouragement(plan, new_step, counts, verb, conf,
                      prefix=f"That matches step {new_step.step_id}, which can be done in any order with the "
                             f"current one. Switching to it.")
    return Guidance(GuidanceKind.FOCUS_SWITCH, g.message,
                    f"'{verb}' matches step {new_step.step_id} in the same order group", new_step.step_id, g.evidence)


def completion_rejected(plan: AssemblyPlan, step: Step, manual: bool) -> Guidance:
    if manual:
        return Guidance(GuidanceKind.NEEDS_MANUAL_CONFIRM,
                        f"Okay. Step {step.step_id} isn't marked finished. Confirm when you're done.",
                        "user rejected completion of a step that cannot be tracked by camera", step.step_id)
    g = instruction(plan, step, [0] * len(step.expected_actions), intro="Okay, let's keep working on this step.",
                    kind=GuidanceKind.COMPLETION_REJECTED, reason="user rejected completion; evidence cleared")
    return g


def skip_warning(step: Step, dependents: Sequence[int]) -> Guidance:
    msg = (f"Skipping step {step.step_id} means it won't be tracked or checked.")
    if dependents:
        msg += " Steps that depend on it: " + ", ".join(str(d) for d in dependents) + "."
    msg += " Skip again with acknowledgement to confirm."
    return Guidance(GuidanceKind.SKIP_WARNING, msg, "skip requires explicit acknowledgement", step.step_id,
                    {"dependents": list(dependents)})


def step_skipped(step: Step) -> Guidance:
    return Guidance(GuidanceKind.STEP_SKIPPED, f"Step {step.step_id} skipped.", "user skipped with acknowledgement",
                    step.step_id)


def plan_complete(plan: AssemblyPlan, skipped: Sequence[int]) -> Guidance:
    msg = "All steps are finished: each one was confirmed by you. I can't verify the physical result."
    if skipped:
        msg = ("All steps are done or skipped. Skipped: " + ", ".join(str(s) for s in skipped) +
               ". I can't verify the physical result.")
    return Guidance(GuidanceKind.PLAN_COMPLETE, msg, "no steps remain", None, {"skipped": list(skipped)})


def simple(kind: GuidanceKind, message: str, reason: str, step_id: Optional[int] = None) -> Guidance:
    return Guidance(kind, message, reason, step_id)


__all__ = [n for n in dir() if not n.startswith("_")]
