"""Observation classification, occurrence detection and matching against a manual step.

Everything here is pure and deterministic. The matcher answers three separate questions:

1. ``classify``    - is this single observation usable evidence at all?
2. ``RunTracker``  - do consecutive usable observations of one verb add up to an *occurrence* of an action?
3. ``match``       - does an occurrence fit the current step (credit), repeat something already counted (extra),
                     happen before something the manual requires first (out of order), or not belong (no match)?

A single frame is never an action. A prediction is never a completion.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Optional, Sequence

from prakriya.assembly.config import EngineConfig
from prakriya.schemas import ExpectedAction, Observation, Severity, Step


class ObsClass(str, Enum):
    LOW_TRACKING = "low_tracking"       # pose tracking too poor to trust anything
    LOW_CONFIDENCE = "low_confidence"   # the model was not sure
    AMBIGUOUS = "ambiguous"             # the runner-up verb is almost as likely as the top verb
    IDLE = "idle"                       # confident 'none': no action
    UNKNOWN = "unknown"                 # confident 'other': an action the vocabulary cannot name
    ACTION = "action"                   # usable evidence of a named action


def classify(obs: Observation, cfg: EngineConfig) -> tuple[ObsClass, str]:
    if obs.tracking_quality < cfg.min_tracking_quality:
        return ObsClass.LOW_TRACKING, (f"tracking quality {obs.tracking_quality:.2f} is below "
                                       f"{cfg.min_tracking_quality:.2f}")
    if obs.confidence < cfg.min_confidence:
        return ObsClass.LOW_CONFIDENCE, f"confidence {obs.confidence:.2f} is below {cfg.min_confidence:.2f}"
    if obs.runner_up_confidence is not None and obs.confidence - obs.runner_up_confidence < cfg.ambiguity_margin:
        return ObsClass.AMBIGUOUS, (f"'{obs.verb}' ({obs.confidence:.2f}) is within {cfg.ambiguity_margin:.2f} of "
                                    f"'{obs.runner_up_verb}' ({obs.runner_up_confidence:.2f})")
    if obs.verb == "none":
        return ObsClass.IDLE, "confident: no action"
    if obs.verb == "other":
        return ObsClass.UNKNOWN, "confident, but the action has no name in the vocabulary"
    return ObsClass.ACTION, f"usable evidence of '{obs.verb}'"


@dataclass
class RunTracker:
    """Turns a stream of classified observations into occurrences of actions.

    A run is consecutive usable observations of the same verb. Unusable observations (low confidence, ambiguous,
    poor tracking) neither extend nor break a run unless ``max_gap_s`` passes. A confident idle observation, an
    unknown action or a different verb ends the run. One run yields at most one 'occurrence' event (at
    ``min_run_observations``) and one 'sustained' event (at ``correction_min_run_observations``).
    """
    verb: Optional[str] = None
    count: int = 0
    last_t: Optional[float] = None
    occurrence_emitted: bool = False
    sustained_emitted: bool = False

    def end(self) -> None:
        self.verb, self.count, self.last_t = None, 0, None
        self.occurrence_emitted = self.sustained_emitted = False

    def consume(self) -> None:
        """Mark the current run as already used so it cannot be credited again (after undo or a step change)."""
        if self.verb is not None:
            self.occurrence_emitted = self.sustained_emitted = True

    def feed(self, cls: ObsClass, obs: Observation, cfg: EngineConfig) -> list[str]:
        if self.verb is not None and self.last_t is not None and obs.t - self.last_t > cfg.max_gap_s:
            self.end()
        if cls == ObsClass.ACTION:
            if self.verb == obs.verb:
                self.count += 1
            else:
                self.end()
                self.verb, self.count = obs.verb, 1
            self.last_t = obs.t
            events = []
            if self.count >= cfg.min_run_observations and not self.occurrence_emitted:
                self.occurrence_emitted = True
                events.append("occurrence")
            if self.count >= cfg.correction_min_run_observations and not self.sustained_emitted:
                self.sustained_emitted = True
                events.append("sustained")
            return events
        if cls in (ObsClass.IDLE, ObsClass.UNKNOWN):
            self.end()
        return []


# ---- matching against a step -------------------------------------------------------------------------------------

class MatchKind(str, Enum):
    CREDIT = "credit"                # counts toward an expected action
    EXTRA = "extra"                  # matches only actions that are already satisfied
    OUT_OF_ORDER = "out_of_order"    # matches an action, but the manual requires another one first
    NO_MATCH = "no_match"            # not an action of this step


@dataclass(frozen=True)
class Match:
    kind: MatchKind
    index: Optional[int] = None            # expected-action index credited / matched
    blocking_index: Optional[int] = None   # for OUT_OF_ORDER: the action that must come first


def required(step: Step, index: int) -> int:
    ea = step.expected_actions[index]
    return ea.min_occurrences * step.repeat_count


def verb_matches(ea: ExpectedAction, verb: str) -> bool:
    return verb == ea.verb or verb in ea.alternatives


def step_verbs(step: Step) -> set[str]:
    out: set[str] = set()
    for ea in step.expected_actions:
        out.add(ea.verb)
        out.update(ea.alternatives)
    return out


def is_trackable(step: Step) -> bool:
    """A step can be judged from observations only if it has at least one REQUIRED expected action."""
    if any(u.severity == Severity.BLOCKING for u in step.uncertainty):
        return False
    return any(not ea.optional for ea in step.expected_actions)


def new_counts(step: Step) -> list[int]:
    return [0] * len(step.expected_actions)


def satisfied(step: Step, counts: Sequence[int]) -> bool:
    if not is_trackable(step):
        return False
    return all(counts[i] >= required(step, i) for i, ea in enumerate(step.expected_actions) if not ea.optional)


def frontier(step: Step, counts: Sequence[int]) -> int:
    """Index of the first required action that is not yet satisfied (len() when all are)."""
    for i, ea in enumerate(step.expected_actions):
        if not ea.optional and counts[i] < required(step, i):
            return i
    return len(step.expected_actions)


def match(step: Step, counts: Sequence[int], verb: str) -> Match:
    candidates = [i for i, ea in enumerate(step.expected_actions) if verb_matches(ea, verb)]
    if not candidates:
        return Match(MatchKind.NO_MATCH)
    open_ = [i for i in candidates if counts[i] < required(step, i)]
    if not open_:
        return Match(MatchKind.EXTRA, candidates[0])
    if not step.actions_ordered:
        required_open = [i for i in open_ if not step.expected_actions[i].optional]
        return Match(MatchKind.CREDIT, (required_open or open_)[0])
    f = frontier(step, counts)
    eligible = [i for i in open_ if i <= f]
    if eligible:
        return Match(MatchKind.CREDIT, eligible[0])
    return Match(MatchKind.OUT_OF_ORDER, open_[0], f)
