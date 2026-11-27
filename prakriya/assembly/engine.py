"""The assembly engine: a deterministic, model-independent state machine.

Inputs are ``Observation`` objects (verb + confidence at a time) and user commands. It never looks at pixels, never
loads a model and never reads the clock: all time comes from observation timestamps, so a simulated session replays
identically. See docs/ASSEMBLY_ENGINE.md for the transition table and what the engine can and cannot infer.

Core safety rules
* Only the USER can complete or skip a step. Observations can at most move a step to ``appears_complete``.
* Unusable observations (low confidence, ambiguous, unnamed action, poor tracking) never credit and never correct.
* A correction needs a SUSTAINED, confident, consistent mismatching run, and is rate-limited.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Optional, Sequence

from prakriya.assembly import guidance as G
from prakriya.assembly.config import EngineConfig
from prakriya.assembly.guidance import Guidance, GuidanceKind
from prakriya.assembly.history import EventLog, ObservationLog, UndoStack
from prakriya.assembly.matcher import (MatchKind, ObsClass, RunTracker, classify, is_trackable, match,
                                       new_counts, satisfied, step_verbs)
from prakriya.assembly.session import SessionCore, StepRecord, initial_core, step_summary
from prakriya.manual.validator import validate_plan
from prakriya.schemas import AssemblyPlan, Observation, PlanIssue, SessionStatus, Severity, Step, StepStatus

WAITING = (StepStatus.APPEARS_COMPLETE, StepStatus.NEEDS_CONFIRMATION)
COOLDOWN_KINDS = {GuidanceKind.ENCOURAGEMENT, GuidanceKind.CORRECTION_ORDER, GuidanceKind.CORRECTION_LATER_STEP,
                  GuidanceKind.CORRECTION_UNRELATED, GuidanceKind.UNCLEAR, GuidanceKind.REQUEST_VIEW,
                  GuidanceKind.FOCUS_SWITCH}


class AssemblyError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


class PlanError(AssemblyError):
    def __init__(self, message: str, issues: Sequence[PlanIssue] = ()):
        super().__init__("invalid_plan", message)
        self.issues = list(issues)


class InvalidTransition(AssemblyError):
    """The command is not allowed in the current state. Nothing was changed."""


class InvalidObservation(AssemblyError):
    """The observation itself is unacceptable (e.g. time went backwards). Nothing was changed."""


@dataclass
class CommandResult:
    applied: bool
    guidance: Optional[Guidance]
    requires_acknowledgement: bool = False
    events: list[dict] = field(default_factory=list)


@dataclass
class ObservationOutcome:
    accepted: bool
    t: float
    verb: str
    confidence: float
    classification: str
    decision: str
    reason: str
    step_id: Optional[int]
    step_state: Optional[str]
    credited: bool = False
    guidance: Optional[Guidance] = None


class AssemblyEngine:
    def __init__(self, plan: AssemblyPlan, config: EngineConfig | None = None, session_id: str = "local"):
        issues = validate_plan(plan)
        blocking = [i for i in issues if i.severity == Severity.BLOCKING]
        if blocking:
            raise PlanError("The plan has blocking problems that must be resolved before assembly: "
                            + "; ".join(i.message for i in blocking), blocking)
        self.plan, self.cfg, self.session_id = plan, config or EngineConfig(), session_id
        self.plan_issues = issues
        self._steps = {s.step_id: s for s in plan.steps}
        self._order = [s.step_id for s in plan.steps]
        self.core: SessionCore = initial_core(plan)
        self.events = EventLog()
        self.observations = ObservationLog(self.cfg.max_logged_observations)
        self.undo_stack = UndoStack(self.cfg.undo_depth)
        self.resets = 0

    # ---- helpers --------------------------------------------------------------------------------------------
    @property
    def status(self) -> SessionStatus:
        return self.core.status

    @property
    def current_step(self) -> Optional[Step]:
        sid = self.core.current_step_id
        return self._steps[sid] if sid is not None else None

    def _rec(self, sid: Optional[int] = None) -> StepRecord:
        return self.core.steps[sid if sid is not None else self.core.current_step_id]

    def _prereqs_done(self, step: Step) -> bool:
        return all(self.core.steps[p].state in (StepStatus.COMPLETED, StepStatus.SKIPPED) for p in step.prerequisites)

    def _next_available(self, exclude: Optional[int] = None) -> Optional[int]:
        for sid in self._order:
            if sid == exclude:
                continue
            if self.core.steps[sid].state in (StepStatus.PENDING, StepStatus.ACTIVE) and self._prereqs_done(self._steps[sid]):
                return sid
        return None

    def _need(self, op: str, statuses: Sequence[SessionStatus]) -> None:
        if self.core.status not in statuses:
            raise InvalidTransition(f"{op}_not_allowed", f"Cannot {op} while the session is {self.core.status.value}.")

    def _need_waiting(self, op: str) -> StepRecord:
        self._need(op, (SessionStatus.ACTIVE,))
        rec = self._rec()
        if rec.state not in WAITING:
            raise InvalidTransition("step_not_ready", f"Cannot {op}: step {self.core.current_step_id} is "
                                    f"{rec.state.value}, not waiting for confirmation. Use skip to move on without it.")
        return rec

    def _say(self, g: Guidance, t: Optional[float] = None) -> Guidance:
        self.core.guidance = g
        self.events.add("guidance", t if t is not None else self.core.last_t, g.step_id, guidance_kind=g.kind.value,
                        reason=g.reason)
        return g

    def _instr(self, sid: int, intro: str = "", kind: GuidanceKind = GuidanceKind.INSTRUCTION,
               reason: str = "instruction") -> Guidance:
        step, rec = self._steps[sid], self.core.steps[sid]
        g = G.instruction(self.plan, step, rec.counts, intro, kind, reason)
        extra = ""
        if rec.state == StepStatus.APPEARS_COMPLETE:
            extra = " This step already appears finished. Say confirm to continue, or reject."
        elif rec.state == StepStatus.NEEDS_CONFIRMATION:
            extra = " I can't track this step by camera: tell me when it's done (confirm), or skip it."
        return Guidance(g.kind, g.message + extra, g.reason, g.step_id, g.evidence) if extra else g

    def _result(self, g: Optional[Guidance], seq: int, applied: bool = True, ack: bool = False) -> CommandResult:
        return CommandResult(applied, g, ack, self.events.since(seq))

    def _activate(self, sid: int) -> None:
        c, step = self.core, self._steps[sid]
        c.steps[sid].state = StepStatus.ACTIVE if is_trackable(step) else StepStatus.NEEDS_CONFIRMATION
        self._reset_timers()
        c.current_step_id = sid
        c.last_emitted = {}

    def _reset_timers(self) -> None:
        c = self.core
        c.last_activity_t = c.waiting_since_t = c.misfit = None
        c.unclear_since_t = c.low_tracking_since_t = None
        c.run.consume()

    def _advance(self) -> Guidance:
        c = self.core
        nxt = self._next_available()
        if nxt is None:
            c.status, c.current_step_id = SessionStatus.COMPLETED, None
            skipped = [s for s in c.trail if c.steps[s].state == StepStatus.SKIPPED]
            self.events.add("plan_complete", c.last_t, skipped=skipped)
            return self._say(G.plan_complete(self.plan, skipped))
        self._activate(nxt)
        return self._say(self._instr(nxt, "Next.", GuidanceKind.STEP_ADVANCED, "previous step finished by the user"))

    def _finish(self, via: str, state: StepStatus) -> Guidance:
        c = self.core
        sid = c.current_step_id
        rec = c.steps[sid]
        rec.state, rec.finished_via = state, via
        c.trail.append(sid)
        self.events.add(via, c.last_t, sid)
        return self._advance()

    # ---- session commands -----------------------------------------------------------------------------------
    def start(self) -> CommandResult:
        self._need("start", (SessionStatus.IDLE,))
        seq = len(self.events)
        self.core.status = SessionStatus.ACTIVE
        sid = self._next_available()
        self._activate(sid)
        self.events.add("start", None, sid)
        return self._result(self._say(self._instr(sid, "Let's begin.", reason="session started")), seq)

    def pause(self) -> CommandResult:
        self._need("pause", (SessionStatus.ACTIVE,))
        seq = len(self.events)
        self.core.status = SessionStatus.PAUSED
        self.events.add("pause", self.core.last_t, self.core.current_step_id)
        return self._result(self._say(G.simple(GuidanceKind.PAUSED, "Paused. Say resume when you're ready.",
                                               "user paused", self.core.current_step_id)), seq)

    def resume(self) -> CommandResult:
        self._need("resume", (SessionStatus.PAUSED,))
        seq = len(self.events)
        c = self.core
        c.status = SessionStatus.ACTIVE
        c.run.end()
        c.last_activity_t = c.waiting_since_t = c.unclear_since_t = c.low_tracking_since_t = None
        c.misfit = None
        self.events.add("resume", c.last_t, c.current_step_id)
        g = self._instr(c.current_step_id, "Resuming.", GuidanceKind.RESUMED, "user resumed")
        return self._result(self._say(g), seq)

    def repeat(self) -> CommandResult:
        self._need("repeat", (SessionStatus.ACTIVE, SessionStatus.PAUSED))
        seq = len(self.events)
        self.events.add("repeat", self.core.last_t, self.core.current_step_id)
        g = self._instr(self.core.current_step_id, reason="user asked to repeat the instruction")
        return self._result(self._say(g), seq)

    def confirm(self) -> CommandResult:
        return self._confirm("confirm")

    def next(self) -> CommandResult:
        return self._confirm("next")

    def _confirm(self, via: str) -> CommandResult:
        self._need_waiting(via)
        seq = len(self.events)
        self.undo_stack.push(via, self.core)
        return self._result(self._finish(via, StepStatus.COMPLETED), seq)

    def reject(self) -> CommandResult:
        rec = self._need_waiting("reject")
        seq = len(self.events)
        c, sid = self.core, self.core.current_step_id
        step = self._steps[sid]
        self.undo_stack.push("reject", c)
        manual = rec.state == StepStatus.NEEDS_CONFIRMATION
        if not manual:
            rec.counts, rec.state = new_counts(step), StepStatus.ACTIVE
            self._reset_timers()
        else:
            c.waiting_since_t = None
        self.events.add("reject", c.last_t, sid, manual=manual)
        return self._result(self._say(G.completion_rejected(self.plan, step, manual)), seq)

    def skip(self, acknowledge: bool = False) -> CommandResult:
        self._need("skip", (SessionStatus.ACTIVE,))
        c, sid = self.core, self.core.current_step_id
        rec, step = c.steps[sid], self._steps[sid]
        if rec.state == StepStatus.APPEARS_COMPLETE:
            raise InvalidTransition("step_appears_complete", f"Step {sid} already appears finished; confirm it "
                                    "instead of skipping.")
        seq = len(self.events)
        dependents = [s.step_id for s in self.plan.steps if sid in s.prerequisites]
        if not acknowledge:
            self.events.add("skip_warning", c.last_t, sid, dependents=dependents)
            return self._result(self._say(G.skip_warning(step, dependents)), seq, applied=False, ack=True)
        self.undo_stack.push("skip", c)
        said = G.step_skipped(step)
        adv = self._finish("skip", StepStatus.SKIPPED)
        merged = Guidance(adv.kind, f"{said.message} {adv.message}", adv.reason, adv.step_id, adv.evidence)
        return self._result(self._say(merged), seq)

    def back(self) -> CommandResult:
        self._need("back", (SessionStatus.ACTIVE, SessionStatus.COMPLETED))
        c = self.core
        if not c.trail:
            raise InvalidTransition("nothing_to_go_back_to", "There is no earlier step to go back to.")
        seq = len(self.events)
        self.undo_stack.push("back", c)
        if c.current_step_id is not None:
            cur = c.steps[c.current_step_id]
            cur.state, cur.counts = StepStatus.PENDING, new_counts(self._steps[c.current_step_id])
        sid = c.trail.pop()
        rec = c.steps[sid]
        rec.counts, rec.finished_via = new_counts(self._steps[sid]), None
        c.status = SessionStatus.ACTIVE
        self._activate(sid)
        self.events.add("back", c.last_t, sid)
        return self._result(self._say(self._instr(sid, "Going back.", GuidanceKind.STEP_BACK,
                                                  "user went back; evidence for this step was cleared")), seq)

    def undo(self) -> CommandResult:
        self._need("undo", (SessionStatus.ACTIVE, SessionStatus.COMPLETED))
        if not len(self.undo_stack):
            raise InvalidTransition("nothing_to_undo", "There is nothing to undo.")
        seq = len(self.events)
        entry = self.undo_stack.pop()
        t_now = self.core.last_t
        self.core = entry.state
        self.core.last_t = t_now
        if entry.consumed_run is not None:       # the undone credit must not be re-earned by the same run
            verb, t = entry.consumed_run
            self.core.run = RunTracker(verb, self.cfg.min_run_observations, t, True, True)
        self.events.add("undo", t_now, self.core.current_step_id, undone=entry.label)
        c = self.core
        if c.status == SessionStatus.COMPLETED:
            g = G.plan_complete(self.plan, [s for s in c.trail if c.steps[s].state == StepStatus.SKIPPED])
            g = Guidance(GuidanceKind.UNDONE, f"Undid {entry.label}. {g.message}", g.reason, None, g.evidence)
        else:
            g = self._instr(c.current_step_id, f"Undid {entry.label}.", GuidanceKind.UNDONE,
                            f"user undid '{entry.label}'")
        return self._result(self._say(g), seq)

    def reset(self) -> CommandResult:
        seq = len(self.events)
        self.core = initial_core(self.plan)
        self.observations.clear()
        self.undo_stack.clear()
        self.resets += 1
        self.events.add("reset", None)
        return self._result(self._say(G.simple(GuidanceKind.RESET, "Session reset. Say start to begin again.",
                                               "user reset the session")), seq)

    # ---- observations ---------------------------------------------------------------------------------------
    def observe_many(self, observations: Sequence[Observation]) -> list[ObservationOutcome]:
        """All-or-nothing validation up front (state and timestamps), then in-order processing."""
        if self.core.status == SessionStatus.IDLE:
            raise InvalidTransition("not_started", "The session has not been started.")
        last = self.core.last_t
        for o in observations:
            if last is not None and o.t < last:
                raise InvalidObservation("timestamp_decreased", f"Observation time {o.t} is earlier than {last}; "
                                         "timestamps must not decrease.")
            last = o.t
        return [self.observe(o) for o in observations]

    def _ignored(self, obs: Observation, decision: str, reason: str) -> ObservationOutcome:
        c = self.core
        self.observations.add(obs, None, decision, c.current_step_id)
        return ObservationOutcome(False, obs.t, obs.verb, obs.confidence, "not_processed", decision, reason,
                                  c.current_step_id, self._rec().state.value if c.current_step_id else None)

    def observe(self, obs: Observation) -> ObservationOutcome:
        c = self.core
        if c.status == SessionStatus.IDLE:
            raise InvalidTransition("not_started", "The session has not been started.")
        if c.last_t is not None and obs.t < c.last_t:
            raise InvalidObservation("timestamp_decreased", f"Observation time {obs.t} is earlier than "
                                     f"{c.last_t}; timestamps must not decrease.")
        if c.status == SessionStatus.PAUSED:
            return self._ignored(obs, "ignored_paused", "The session is paused; observations are not used.")
        if c.status == SessionStatus.COMPLETED:
            return self._ignored(obs, "ignored_completed", "All steps are finished; observations are not used.")

        pre = copy.deepcopy(c)
        c.last_t = obs.t
        cls, why = classify(obs, self.cfg)
        sid = c.current_step_id
        step, rec = self._steps[sid], c.steps[sid]
        self._update_class_timers(cls, obs.t)
        run_events = c.run.feed(cls, obs, self.cfg)
        out = ObservationOutcome(True, obs.t, obs.verb, obs.confidence, cls.value, "no_change", why, sid,
                                 rec.state.value)

        if rec.state == StepStatus.ACTIVE:
            for ev in run_events:
                if ev == "occurrence":
                    self._on_occurrence(obs, pre, out)
                elif ev == "sustained":
                    self._on_sustained(obs, out)
            step, rec = self._steps[c.current_step_id], c.steps[c.current_step_id]
            if rec.state == StepStatus.ACTIVE and out.guidance is None:
                self._notices(obs.t, step, out)
        else:
            self._waiting_housekeeping(obs.t, step, rec, out)

        if out.decision == "no_change":
            out.decision = {ObsClass.IDLE: "idle", ObsClass.LOW_TRACKING: "low_tracking_ignored",
                            ObsClass.LOW_CONFIDENCE: "low_confidence_ignored", ObsClass.AMBIGUOUS: "ambiguous_ignored",
                            ObsClass.UNKNOWN: "unknown_action", ObsClass.ACTION: "evidence_accumulating"}[cls]
            if rec.state in WAITING:
                out.decision = "awaiting_confirmation"
        out.step_id, out.step_state = c.current_step_id, c.steps[c.current_step_id].state.value
        self.observations.add(obs, cls.value, out.decision, sid)
        return out

    def _update_class_timers(self, cls: ObsClass, t: float) -> None:
        c = self.core
        if cls == ObsClass.LOW_TRACKING:
            c.low_tracking_since_t = t if c.low_tracking_since_t is None else c.low_tracking_since_t
        else:
            c.low_tracking_since_t = None
        if cls in (ObsClass.LOW_CONFIDENCE, ObsClass.AMBIGUOUS, ObsClass.UNKNOWN):
            c.unclear_since_t = t if c.unclear_since_t is None else c.unclear_since_t
        elif cls in (ObsClass.ACTION, ObsClass.IDLE):
            c.unclear_since_t = None

    def _emit(self, g: Guidance, t: float, cooldown: bool = True) -> Optional[Guidance]:
        c = self.core
        if cooldown and g.kind in COOLDOWN_KINDS:
            last = c.last_emitted.get(g.kind.value)
            if last is not None and t - last < self.cfg.guidance_cooldown_s:
                return None
        c.last_emitted[g.kind.value] = t
        return self._say(g, t)

    def _later_step_for(self, current_sid: int, verb: str) -> Optional[int]:
        idx = self._order.index(current_sid)
        for sid in self._order[idx + 1:]:
            if self.core.steps[sid].state == StepStatus.PENDING and verb in step_verbs(self._steps[sid]):
                return sid
        return None

    def _sibling_for(self, step: Step, verb: str) -> Optional[int]:
        if step.order_group is None:
            return None
        for sid in self._order:
            other = self._steps[sid]
            if (sid != step.step_id and other.order_group == step.order_group and is_trackable(other)
                    and self.core.steps[sid].state in (StepStatus.PENDING, StepStatus.ACTIVE)
                    and self._prereqs_done(other)
                    and match(other, self.core.steps[sid].counts, verb).kind == MatchKind.CREDIT):
                return sid
        return None

    def _on_occurrence(self, obs: Observation, pre: SessionCore, out: ObservationOutcome) -> None:
        c = self.core
        step, rec = self._steps[c.current_step_id], c.steps[c.current_step_id]
        m = match(step, rec.counts, obs.verb)
        if m.kind == MatchKind.CREDIT:
            self._credit(obs, pre, out, step.step_id, m.index)
            return
        if m.kind == MatchKind.EXTRA:
            out.decision = "extra_repetition"
            out.reason = (f"'{obs.verb}' repeats an action this step already has enough of; it is recorded but not "
                          "counted again")
            return
        if m.kind == MatchKind.NO_MATCH:
            sib = self._sibling_for(step, obs.verb)
            if sib is not None:
                self._switch_focus(obs, pre, out, sib)
                return
            later = self._later_step_for(step.step_id, obs.verb)
            c.misfit = ({"kind": "later", "verb": obs.verb, "later": later} if later is not None
                        else {"kind": "unrelated", "verb": obs.verb})
            out.reason = f"'{obs.verb}' is not an expected action of this step; waiting to see if it is sustained"
        else:
            c.misfit = {"kind": "order", "verb": obs.verb, "matched": m.index, "blocking": m.blocking_index}
            out.reason = (f"'{obs.verb}' belongs to this step but the manual requires "
                          f"'{step.expected_actions[m.blocking_index].verb}' first; waiting to see if it is sustained")
        out.decision = "misfit_pending"

    def _credit(self, obs: Observation, pre: SessionCore, out: ObservationOutcome, sid: int, index: int,
                switched: bool = False) -> None:
        c = self.core
        step, rec = self._steps[sid], c.steps[sid]
        self.undo_stack.push("credit", pre, consumed_run=(obs.verb, obs.t))
        rec.counts[index] += 1
        c.last_activity_t, c.misfit = obs.t, None
        out.credited = True
        self.events.add("credit", obs.t, sid, verb=obs.verb, action_index=index, counts=list(rec.counts))
        if satisfied(step, rec.counts):
            rec.state, c.waiting_since_t = StepStatus.APPEARS_COMPLETE, obs.t
            out.decision, out.reason = "credited_step_appears_complete", \
                f"'{obs.verb}' completed the observed evidence for step {sid}; waiting for the user's confirmation"
            ask = G.ask_confirm_appears_complete(step)
            if switched:
                note = (f"That matches step {sid}, which can be done in any order with the previous one. "
                        "Switching to it. ")
                ask = Guidance(GuidanceKind.FOCUS_SWITCH, note + ask.message,
                               f"'{obs.verb}' matches step {sid} in the same order group; " + ask.reason, sid,
                               ask.evidence)
            out.guidance = self._say(ask, obs.t)
            c.last_emitted[GuidanceKind.ASK_CONFIRM.value] = obs.t
            return
        out.decision = "credited_switched_focus" if switched else "credited"
        out.reason = f"a sustained, confident '{obs.verb}' counted toward step {sid}"
        g = (G.focus_switch if switched else G.encouragement)(self.plan, step, rec.counts, obs.verb, obs.confidence)
        out.guidance = self._emit(g, obs.t)

    def _switch_focus(self, obs: Observation, pre: SessionCore, out: ObservationOutcome, sib: int) -> None:
        c = self.core
        old = c.steps[c.current_step_id]
        if sum(old.counts) == 0:
            old.state = StepStatus.PENDING
        m = match(self._steps[sib], c.steps[sib].counts, obs.verb)
        c.steps[sib].state = StepStatus.ACTIVE
        c.current_step_id = sib
        self._reset_timers()
        c.last_emitted = {}
        self.events.add("focus_switch", obs.t, sib)
        self._credit(obs, pre, out, sib, m.index, switched=True)

    def _on_sustained(self, obs: Observation, out: ObservationOutcome) -> None:
        c = self.core
        mf = c.misfit
        if not mf or mf["verb"] != obs.verb:
            return
        step = self._steps[c.current_step_id]
        if mf["kind"] == "order":
            g = G.correction_order(self.plan, step, step.expected_actions[mf["matched"]],
                                   step.expected_actions[mf["blocking"]], obs.verb)
        elif mf["kind"] == "later":
            g = G.correction_later_step(step, mf["later"], obs.verb)
        else:
            g = G.correction_unrelated(step, obs.verb)
        c.misfit = None
        emitted = self._emit(g, obs.t)
        out.guidance = emitted
        out.decision = f"correction_{mf['kind']}" if emitted else "correction_suppressed_by_cooldown"
        out.reason = g.reason

    def _notices(self, t: float, step: Step, out: ObservationOutcome) -> None:
        c = self.core
        if c.last_activity_t is None:
            c.last_activity_t = t
        if c.low_tracking_since_t is not None and t - c.low_tracking_since_t >= self.cfg.low_tracking_notice_s:
            g = self._emit(G.request_view(step, t - c.low_tracking_since_t), t)
            if g:
                c.low_tracking_since_t = t
                out.guidance, out.decision, out.reason = g, "request_view", g.reason
                return
        if c.unclear_since_t is not None and t - c.unclear_since_t >= self.cfg.unclear_notice_s:
            g = self._emit(G.unclear(step, t - c.unclear_since_t), t)
            if g:
                c.unclear_since_t = t
                out.guidance, out.decision, out.reason = g, "unclear_notice", g.reason
                return
        if t - c.last_activity_t >= self.cfg.stuck_after_s:
            g = self._emit(G.stuck(step, t - c.last_activity_t), t, cooldown=False)
            c.last_activity_t = t
            out.guidance, out.decision, out.reason = g, "stuck_offer", g.reason

    def _waiting_housekeeping(self, t: float, step: Step, rec: StepRecord, out: ObservationOutcome) -> None:
        c = self.core
        if c.waiting_since_t is None:
            c.waiting_since_t = t
        elif t - c.waiting_since_t >= self.cfg.confirm_reprompt_s:
            g = (G.ask_confirm_appears_complete(step) if rec.state == StepStatus.APPEARS_COMPLETE
                 else G.needs_manual_confirm(step, "this step cannot be tracked by camera and is still unconfirmed"))
            out.guidance = self._emit(g, t, cooldown=False)
            c.waiting_since_t = t
            out.decision, out.reason = "confirmation_reprompt", g.reason

    # ---- read-only view -------------------------------------------------------------------------------------
    def state(self) -> dict:
        c = self.core
        cur = self.current_step
        conf = {"required": False}
        if cur is not None and c.steps[cur.step_id].state in WAITING:
            manual = c.steps[cur.step_id].state == StepStatus.NEEDS_CONFIRMATION
            conf = {"required": True, "step_id": cur.step_id, "kind": "manual" if manual else "appears_complete",
                    "prompt": (G.needs_manual_confirm(cur, "manual step") if manual
                               else G.ask_confirm_appears_complete(cur)).message}
        return {
            "session_id": self.session_id, "status": c.status.value,
            "plan": {"plan_id": self.plan.plan_id, "product": self.plan.product,
                     "review_status": self.plan.review_status.value, "steps": len(self.plan.steps)},
            "current_step": step_summary(cur, c.steps[cur.step_id]) if cur else None,
            "steps": [step_summary(s, c.steps[s.step_id]) for s in self.plan.steps],
            "confirmation": conf, "guidance": c.guidance.to_dict() if c.guidance else None,
            "skipped_steps": [s for s in c.trail if c.steps[s].state == StepStatus.SKIPPED],
            "observations_received": self.observations.total, "last_observation_t": c.last_t,
            "can_undo": c.status in (SessionStatus.ACTIVE, SessionStatus.COMPLETED) and len(self.undo_stack) > 0,
            "can_back": c.status in (SessionStatus.ACTIVE, SessionStatus.COMPLETED) and bool(c.trail),
            "resets": self.resets,
            "limits": ("Step states come from the user's confirmations. 'appears_complete' means the expected "
                       "actions were observed; it is not a physical verification."),
        }
