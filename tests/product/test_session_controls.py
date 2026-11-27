"""Exact semantics of every user command, and which transitions are refused."""
import pytest

from prakriya.assembly import AssemblyEngine, InvalidObservation, InvalidTransition
from prakriya.schemas import SessionStatus as S
from prakriya.schemas import StepStatus as T
from tests.product.helpers import feed, plan, started, step, tl


def two_steps():
    return plan(step(1, "attach", instruction="Attach A."), step(2, "flip", prerequisites=[1], instruction="Flip it."))


def at_complete(p=None):
    e = started(p or two_steps())
    t = tl().add("attach", 1.0)
    feed(e, t)
    return e, t


def st(e, sid=None):
    return e.core.steps[sid or e.core.current_step_id].state


# ---- 12, 15, 16: confirm -> next step -> end of plan ---------------------------------------------------------
def test_confirm_completes_the_step_and_activates_the_next():
    e, _ = at_complete()
    r = e.confirm()
    assert st(e, 1) == T.COMPLETED and e.core.current_step_id == 2 and st(e) == T.ACTIVE
    assert r.guidance.kind.value == "step_advanced" and "Step 2" in r.guidance.message
    assert e.core.steps[1].finished_via == "confirm"


def test_confirming_the_last_step_completes_the_session_with_an_honest_message():
    e, t = at_complete()
    e.confirm()
    feed(e, t.idle(0.5).add("flip", 1.0))
    r = e.confirm()
    assert e.status == S.COMPLETED and e.core.current_step_id is None
    assert r.guidance.kind.value == "plan_complete" and "can't verify the physical result" in r.guidance.message
    assert e.state()["current_step"] is None


def test_observations_after_completion_are_ignored():
    e, t = at_complete(plan(step(1, "attach")))
    e.confirm()
    out = feed(e, t.idle(0.3).add("attach", 0.5))
    assert not any(o.accepted for o in out) and out[0].decision == "ignored_completed"


# ---- 13: reject -------------------------------------------------------------------------------------------
def test_reject_returns_to_active_and_clears_the_evidence():
    e, t = at_complete()
    r = e.reject()
    assert st(e) == T.ACTIVE and e.core.steps[1].counts == [0] and e.core.current_step_id == 1
    assert r.guidance.kind.value == "completion_rejected" and "keep working" in r.guidance.message
    feed(e, t.idle(0.6).add("attach", 1.0))                     # needs fresh evidence
    assert st(e) == T.APPEARS_COMPLETE


def test_reject_does_not_let_the_old_run_recomplete_the_step():
    e, t = at_complete()
    feed(e, t.add("attach", 0.0001))                            # the run is still in progress
    e.reject()
    feed(e, t.add("attach", 2.0))                               # same continuing run
    assert st(e) == T.ACTIVE


def test_reject_on_a_manual_step_keeps_it_awaiting_confirmation():
    e = started(plan(step(1), step(2, "attach", prerequisites=[1])))
    r = e.reject()
    assert st(e) == T.NEEDS_CONFIRMATION and "Confirm when you're done" in r.guidance.message
    e.confirm()
    assert e.core.current_step_id == 2


# ---- next ---------------------------------------------------------------------------------------------------
def test_next_is_a_confirm_alias_and_refuses_unfinished_steps():
    e = started(two_steps())
    with pytest.raises(InvalidTransition) as ei:
        e.next()
    assert ei.value.code == "step_not_ready" and "skip" in ei.value.message
    assert e.core.current_step_id == 1 and st(e) == T.ACTIVE
    feed(e, tl().add("attach", 1.0))
    e.next()
    assert e.core.current_step_id == 2 and e.core.steps[1].finished_via == "next"


def test_confirm_refused_while_the_step_is_merely_active():
    e = started(two_steps())
    with pytest.raises(InvalidTransition) as ei:
        e.confirm()
    assert ei.value.code == "step_not_ready"


# ---- 17: back ---------------------------------------------------------------------------------------------
def test_back_reopens_the_previous_step_and_clears_both_steps_evidence():
    e, t = at_complete()
    e.confirm()
    feed(e, t.idle(0.5).add("flip", 0.3))
    r = e.back()
    assert e.core.current_step_id == 1 and st(e, 1) == T.ACTIVE and e.core.steps[1].counts == [0]
    assert st(e, 2) == T.PENDING and e.core.steps[2].counts == [0]
    assert r.guidance.kind.value == "step_back" and "Going back" in r.guidance.message
    assert e.core.trail == []


def test_back_from_the_first_step_is_refused():
    e = started(two_steps())
    with pytest.raises(InvalidTransition) as ei:
        e.back()
    assert ei.value.code == "nothing_to_go_back_to"


def test_back_from_a_completed_session_reopens_the_last_step():
    e, t = at_complete(plan(step(1, "attach")))
    e.confirm()
    assert e.status == S.COMPLETED
    e.back()
    assert e.status == S.ACTIVE and e.core.current_step_id == 1 and st(e) == T.ACTIVE


# ---- 18: undo ---------------------------------------------------------------------------------------------
def test_undo_reverts_a_confirmation():
    e, _ = at_complete()
    e.confirm()
    r = e.undo()
    assert e.core.current_step_id == 1 and st(e) == T.APPEARS_COMPLETE and st(e, 2) == T.PENDING
    assert r.guidance.kind.value == "undone" and "Undid confirm" in r.guidance.message
    assert e.core.trail == []


def test_undo_reverts_a_credit_and_the_same_run_cannot_recredit():
    e = started(plan(step(1, "attach")))
    t = tl().add("attach", 0.5)                                  # 3 observations -> credited
    feed(e, t)
    assert st(e) == T.APPEARS_COMPLETE
    e.undo()
    assert e.core.steps[1].counts == [0] and st(e) == T.ACTIVE
    feed(e, t.add("attach", 3.0))                                # the SAME continuing run
    assert e.core.steps[1].counts == [0]
    feed(e, t.idle(0.6).add("attach", 1.0))                      # a genuinely new run
    assert st(e) == T.APPEARS_COMPLETE


def test_undo_reverts_skip_and_back():
    e = started(two_steps())
    e.skip(acknowledge=True)
    e.undo()
    assert e.core.current_step_id == 1 and st(e) == T.ACTIVE and e.core.trail == []

    e2, _ = at_complete()
    e2.confirm()
    e2.back()
    e2.undo()
    assert e2.core.current_step_id == 2 and st(e2, 1) == T.COMPLETED


def test_undo_never_moves_time_backwards_or_erases_the_audit_log():
    e, t = at_complete()
    e.confirm()
    last = e.core.last_t
    n_events = len(e.events)
    e.undo()
    assert e.core.last_t == last and len(e.events) > n_events
    assert any(ev["kind"] == "undo" for ev in e.events.all())


def test_undo_with_nothing_to_undo_is_refused():
    e = started(two_steps())
    with pytest.raises(InvalidTransition) as ei:
        e.undo()
    assert ei.value.code == "nothing_to_undo"


def test_undo_depth_is_bounded():
    e = started(plan(*[step(i, "attach", prerequisites=[i - 1] if i > 1 else []) for i in range(1, 6)]), undo_depth=2)
    t = tl()
    for _ in range(4):
        t.add("attach", 1.0).idle(0.6)
        feed(e, t)
        e.confirm()
    assert len(e.undo_stack) == 2


# ---- 19: skip with warning -----------------------------------------------------------------------------------
def test_skip_without_acknowledgement_only_warns():
    e = started(two_steps())
    r = e.skip()
    assert not r.applied and r.requires_acknowledgement
    assert r.guidance.kind.value == "skip_warning" and "won't be tracked or checked" in r.guidance.message
    assert "Steps that depend on it: 2" in r.guidance.message
    assert e.core.current_step_id == 1 and st(e) == T.ACTIVE and e.core.trail == []


def test_skip_with_acknowledgement_marks_skipped_and_counts_as_satisfied_for_prerequisites():
    e = started(two_steps())
    r = e.skip(acknowledge=True)
    assert r.applied and st(e, 1) == T.SKIPPED and e.core.current_step_id == 2
    assert e.core.steps[1].finished_via == "skip" and "Step 1 skipped" in r.guidance.message


def test_session_completed_with_skips_says_so():
    e = started(plan(step(1, "attach")))
    r = e.skip(acknowledge=True)
    assert e.status == S.COMPLETED and "Skipped: 1" in r.guidance.message and e.state()["skipped_steps"] == [1]


def test_skip_refused_when_the_step_already_appears_complete():
    e, _ = at_complete()
    with pytest.raises(InvalidTransition) as ei:
        e.skip(acknowledge=True)
    assert ei.value.code == "step_appears_complete"


def test_skip_allowed_on_a_manual_step():
    e = started(plan(step(1), step(2, "attach")))
    assert e.skip(acknowledge=True).applied


# ---- 20: pause / resume ----------------------------------------------------------------------------------
def test_pause_ignores_observations_and_resume_restarts_cleanly():
    e = started(plan(step(1, "attach")))
    t = tl().add("attach", 0.3)                                   # a run in progress (2 observations)
    feed(e, t)
    e.pause()
    assert e.status == S.PAUSED
    out = feed(e, t.add("attach", 3.0))
    assert not any(o.accepted for o in out) and out[0].decision == "ignored_paused"
    assert e.core.steps[1].counts == [0]
    r = e.resume()
    assert e.status == S.ACTIVE and "Resuming" in r.guidance.message
    feed(e, t.add("attach", 1.0))
    assert st(e) == T.APPEARS_COMPLETE                            # the pre-pause run did not carry over


def test_paused_session_refuses_progress_commands():
    e, _ = at_complete()
    e.pause()
    for op in (e.confirm, e.reject, e.next, e.back, e.undo, e.pause, e.start):
        with pytest.raises(InvalidTransition):
            op()
    with pytest.raises(InvalidTransition):
        e.skip(acknowledge=True)
    assert e.repeat().applied and e.reset().applied


def test_resume_when_not_paused_is_refused():
    with pytest.raises(InvalidTransition):
        started().resume()


# ---- 21: reset ---------------------------------------------------------------------------------------------
def test_reset_clears_progress_logs_and_allows_a_fresh_start():
    e, t = at_complete()
    e.confirm()
    r = e.reset()
    s = e.state()
    assert e.status == S.IDLE and s["current_step"] is None and s["observations_received"] == 0
    assert all(x["state"] == "pending" for x in s["steps"]) and s["resets"] == 1 and not s["can_undo"]
    assert r.guidance.kind.value == "reset"
    e.start()
    assert e.core.current_step_id == 1 and e.core.steps[1].counts == [0]


def test_reset_works_from_idle_active_paused_and_completed():
    for prep in (lambda e: None, lambda e: e.start(), lambda e: (e.start(), e.pause())):
        e = AssemblyEngine(two_steps())
        prep(e)
        assert e.reset().applied and e.status == S.IDLE


# ---- 22: repeat ------------------------------------------------------------------------------------------
def test_repeat_restates_the_instruction_with_warnings_and_remaining_actions_without_changing_state():
    e = started(plan(step(1, "pick up", "align", instruction="Pick up and align.", warnings=["Sharp edge."])))
    feed(e, tl().add("pick up", 1.0))
    before = (e.core.steps[1].counts[:], e.core.current_step_id)
    r = e.repeat()
    assert "Pick up and align." in r.guidance.message and "Warning: Sharp edge." in r.guidance.message
    assert "Expected: align panel" in r.guidance.message and "pick up" not in r.guidance.message.split("Expected:")[1]
    assert (e.core.steps[1].counts, e.core.current_step_id) == before


def test_repeat_in_the_confirmation_state_mentions_confirming():
    e, _ = at_complete()
    assert "Say confirm" in e.repeat().guidance.message


# ---- 23: invalid transitions ------------------------------------------------------------------------------
@pytest.mark.parametrize("op", ["confirm", "reject", "next", "back", "undo", "pause", "resume", "repeat"])
def test_commands_before_start_are_refused(op):
    e = AssemblyEngine(two_steps())
    with pytest.raises(InvalidTransition):
        getattr(e, op)()
    assert e.status == S.IDLE


def test_start_twice_is_refused():
    with pytest.raises(InvalidTransition) as ei:
        started().start()
    assert ei.value.code == "start_not_allowed"


@pytest.mark.parametrize("op", ["confirm", "reject", "next", "pause", "resume", "skip", "repeat"])
def test_progress_commands_are_refused_when_completed(op):
    e, _ = at_complete(plan(step(1, "attach")))
    e.confirm()
    with pytest.raises(InvalidTransition):
        getattr(e, op)()


def test_refused_commands_change_nothing():
    e = started(two_steps())
    before = e.state()
    n = len(e.events)
    for op in (e.confirm, e.reject, e.next, e.back, e.undo, e.resume, e.start):
        with pytest.raises(InvalidTransition):
            op()
    assert e.state() == before and len(e.events) == n


def test_observation_timestamps_must_not_decrease():
    e, _ = at_complete()
    with pytest.raises(InvalidObservation):
        e.observe(tl().add("attach", 0.2).observations[0])


# ---- state document ----------------------------------------------------------------------------------------
def test_state_document_describes_confirmation_and_limits():
    e, _ = at_complete()
    s = e.state()
    assert s["confirmation"]["required"] and s["confirmation"]["kind"] == "appears_complete"
    assert "not a physical verification" in s["limits"]
    assert s["current_step"]["expected_actions"][0] == {"verb": "attach", "alternatives": [], "optional": False,
                                                        "required": 1, "observed": 1}
    assert s["can_back"] is False and s["can_undo"] is True
