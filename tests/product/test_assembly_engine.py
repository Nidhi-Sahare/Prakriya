"""Engine behaviour driven by SIMULATED observation streams."""
import pytest

from prakriya.assembly import AssemblyEngine, InvalidObservation, InvalidTransition, PlanError
from prakriya.assembly.simulation import Timeline
from prakriya.schemas import AssemblyPlan, Severity, StepStatus, Uncertainty
from tests.product.helpers import (basic_plan, decisions, ea, feed, guidance_kinds, plan, started, step, tl)


def state_of(e, sid=None):
    return e.core.steps[sid or e.core.current_step_id].state


# ---- 1, 2: starting, invalid plans -------------------------------------------------------------------------
def test_start_activates_first_step_and_speaks_instruction():
    e = AssemblyEngine(basic_plan())
    assert e.status.value == "idle"
    r = e.start()
    assert e.status.value == "active" and e.core.current_step_id == 1 and state_of(e) == StepStatus.ACTIVE
    assert "Step 1" in r.guidance.message and "Pick up the panel" in r.guidance.message
    assert r.guidance.kind.value == "instruction"


def test_empty_plan_is_rejected():
    with pytest.raises(PlanError) as ei:
        AssemblyEngine(AssemblyPlan(plan_id="x", steps=[]))
    assert ei.value.issues and ei.value.issues[0].code == "no_steps"


def test_plan_with_blocking_uncertainty_is_rejected():
    bad = plan(step(1, "attach", uncertainty=[Uncertainty(field="parts", reason="diagram unreadable",
                                                          severity=Severity.BLOCKING)]))
    with pytest.raises(PlanError):
        AssemblyEngine(bad)


def test_observe_before_start_is_invalid():
    with pytest.raises(InvalidTransition) as ei:
        AssemblyEngine(basic_plan()).observe(tl().add("attach", 0.2).observations[0])
    assert ei.value.code == "not_started"


# ---- 3: correct action; 11: appears complete; 14: no premature advancement -----------------------------------
def test_correct_action_credits_and_only_appears_complete():
    e = started(plan(step(1, "attach"), step(2, "flip", prerequisites=[1])))
    out = feed(e, tl().add("attach", 1.0))
    assert any(o.credited for o in out)
    assert state_of(e) == StepStatus.APPEARS_COMPLETE
    assert e.core.current_step_id == 1                       # did NOT advance
    assert "appears to be finished" in e.core.guidance.message
    assert "can't check the result physically" in e.core.guidance.message


def test_nothing_ever_advances_without_the_user():
    e = started()
    t = Timeline()
    for _ in range(3):
        t.add("pick up", 1.0).idle(0.5).add("align", 1.0).idle(0.5).add("attach", 1.0).idle(0.5).add("flip", 1.0)
    feed(e, t)
    assert e.core.current_step_id == 1 and state_of(e) == StepStatus.APPEARS_COMPLETE
    assert e.status.value == "active"


def test_further_observations_while_waiting_change_nothing():
    e = started(plan(step(1, "attach"), step(2, "flip", prerequisites=[1])))
    t = tl().add("attach", 1.0)
    feed(e, t)
    out = feed(e, t.add("attach", 1.0))
    assert set(decisions(out)) == {"awaiting_confirmation"} and state_of(e) == StepStatus.APPEARS_COMPLETE


def test_confirmation_is_reprompted_after_the_configured_time():
    e = started(plan(step(1, "attach")), confirm_reprompt_s=5.0)
    t = tl().add("attach", 1.0)
    feed(e, t)
    out = feed(e, t.idle(12.0))
    assert guidance_kinds(out).count("ask_confirm") == 2       # at 5s and at 10s of waiting


# ---- 4: incorrect action; sustained evidence required -------------------------------------------------------
def test_sustained_unrelated_action_is_corrected_with_hedged_wording():
    e = started(plan(step(1, "attach"), step(2, "flip", prerequisites=[1])))
    out = feed(e, tl().add("rotate", 1.6))
    assert "correction_unrelated" in guidance_kinds(out)
    msg = e.core.guidance.message
    assert "I'm seeing" in msg and "If that's intentional" in msg and "wrong" not in msg.lower()
    assert e.core.steps[1].counts == [0] and state_of(e) == StepStatus.ACTIVE


def test_brief_mismatch_gets_no_correction():
    e = started(plan(step(1, "attach")))
    out = feed(e, tl().add("rotate", 1.0))                      # 6 observations < correction_min_run (8)
    assert not guidance_kinds(out) and "misfit_pending" in decisions(out)


def test_action_of_a_later_step_gets_the_later_step_message():
    e = started(plan(step(1, "attach"), step(2, "flip", prerequisites=[1])))
    out = feed(e, tl().add("flip", 1.6))
    assert "correction_later_step" in guidance_kinds(out)
    assert "later step" in e.core.guidance.message and "finish step 1 first" in e.core.guidance.message
    assert e.core.steps[1].counts == [0]


def test_out_of_order_action_explains_what_the_manual_expects_first():
    e = started(plan(step(1, "align", "attach", instruction="x")))
    out = feed(e, tl().add("attach", 1.6))
    assert "correction_order" in guidance_kinds(out)
    assert e.core.guidance.message.startswith("The manual expects you to align")
    assert "before you attach" in e.core.guidance.message
    assert e.core.steps[1].counts == [0, 0]                      # not credited


def test_unordered_step_accepts_the_same_stream_without_correction():
    e = started(plan(step(1, "align", "attach", actions_ordered=False)))
    out = feed(e, tl().add("attach", 1.6))
    assert any(o.credited for o in out) and "correction_order" not in guidance_kinds(out)


# ---- 5, 6: low confidence, unknown, ambiguous, tracking -----------------------------------------------------
def test_low_confidence_is_never_credited_and_triggers_an_unclear_notice():
    e = started(plan(step(1, "attach")))
    out = feed(e, tl().add("attach", 5.0, confidence=0.3))
    assert not any(o.credited for o in out) and e.core.steps[1].counts == [0]
    assert guidance_kinds(out) == ["unclear"]
    assert "couldn't confidently identify" in e.core.guidance.message


def test_unknown_action_never_credits_or_corrects():
    e = started(plan(step(1, "attach")))
    out = feed(e, tl().add("other", 5.0))
    assert set(decisions(out)) - {"unclear_notice"} == {"unknown_action"}
    assert guidance_kinds(out) == ["unclear"] and e.core.steps[1].counts == [0]


def test_ambiguous_observation_is_not_credited():
    e = started(plan(step(1, "attach")))
    out = feed(e, tl().add("attach", 2.0, confidence=0.6, runner_up=("rotate", 0.55)))
    assert not any(o.credited for o in out) and "ambiguous_ignored" in decisions(out)


def test_poor_tracking_blocks_credit_and_asks_for_a_better_view():
    e = started(plan(step(1, "attach")))
    out = feed(e, tl().add("attach", 4.0, tracking_quality=0.2))
    assert not any(o.credited for o in out)
    assert "request_view" in guidance_kinds(out) and "upper body is in view" in e.core.guidance.message


def test_unclear_notice_is_rate_limited():
    e = started(plan(step(1, "attach")), unclear_notice_s=1.0, guidance_cooldown_s=8.0)
    out = feed(e, tl().add("attach", 7.0, confidence=0.3))
    assert guidance_kinds(out).count("unclear") == 1


# ---- 7, 8: multiple expected / alternatives / optional -----------------------------------------------------
def test_multiple_expected_actions_progress_in_order_then_complete():
    e = started(plan(step(1, "pick up", "align")))
    t = tl().add("pick up", 1.0)
    feed(e, t)
    assert state_of(e) == StepStatus.ACTIVE and "Next: align" in e.core.guidance.message
    feed(e, t.idle(0.6).add("align", 1.0))
    assert state_of(e) == StepStatus.APPEARS_COMPLETE and e.core.steps[1].counts == [1, 1]


def test_alternative_verb_is_accepted():
    e = started(plan(step(1, ea("spin", alternatives=["tighten"]))))
    feed(e, tl().add("tighten", 1.0))
    assert state_of(e) == StepStatus.APPEARS_COMPLETE


def test_optional_action_is_never_required_and_never_an_error():
    p = plan(step(1, ea("align", optional=True), "attach"))
    e = started(p)
    feed(e, tl().add("attach", 1.0))
    assert state_of(e) == StepStatus.APPEARS_COMPLETE            # optional align not needed

    e2 = started(p)
    out = feed(e2, tl().add("align", 1.6))                       # doing the optional action is fine
    assert e2.core.steps[1].counts == [1, 0] and "correction_order" not in guidance_kinds(out)
    assert state_of(e2) == StepStatus.ACTIVE


def test_step_with_only_optional_actions_is_manual():
    e = started(plan(step(1, ea("align", optional=True))))
    assert state_of(e) == StepStatus.NEEDS_CONFIRMATION


# ---- 10: repeated observations ----------------------------------------------------------------------------
def test_one_long_run_counts_once_and_a_second_run_counts_again():
    e = started(plan(step(1, ea("attach", min_occurrences=2))))
    t = tl().add("attach", 3.0)
    feed(e, t)
    assert e.core.steps[1].counts == [1] and state_of(e) == StepStatus.ACTIVE
    feed(e, t.idle(0.6).add("attach", 1.0))
    assert e.core.steps[1].counts == [2] and state_of(e) == StepStatus.APPEARS_COMPLETE


def test_repeat_count_needs_that_many_separate_occurrences():
    e = started(plan(step(1, ea("spin", alternatives=["tighten"]), repeat_count=4)))
    t = tl()
    for i in range(3):
        t.add("spin", 1.0).idle(0.6)
    feed(e, t)
    assert e.core.steps[1].counts == [3] and state_of(e) == StepStatus.ACTIVE
    feed(e, t.add("tighten", 1.0))
    assert state_of(e) == StepStatus.APPEARS_COMPLETE


def test_extra_repetition_of_a_satisfied_action_is_not_counted_again():
    e = started(plan(step(1, "pick up", "align")))
    t = tl().add("pick up", 1.0).idle(0.6).add("pick up", 1.0)
    out = feed(e, t)
    assert e.core.steps[1].counts == [1, 0] and "extra_repetition" in decisions(out)


def test_encouragement_is_rate_limited_but_counting_continues():
    e = started(plan(step(1, "attach", repeat_count=3)), guidance_cooldown_s=8.0)
    t = tl()
    for _ in range(2):
        t.add("attach", 1.0).idle(0.6)
    out = feed(e, t)
    assert e.core.steps[1].counts == [2]
    assert guidance_kinds(out).count("encouragement") == 1       # second credit was within the cooldown


# ---- stuck, manual steps, order groups ------------------------------------------------------------------
def test_stuck_offer_after_long_inactivity_only():
    e = started(plan(step(1, "attach")), stuck_after_s=20.0)
    t = tl().idle(19.0)
    out = feed(e, t)
    assert "stuck" not in guidance_kinds(out)
    out = feed(e, t.idle(60.0))
    assert "stuck" in guidance_kinds(out) and "explain it again" in e.core.guidance.message


def test_manual_step_cannot_be_completed_by_observations():
    e = started(plan(step(1), step(2, "attach", prerequisites=[1])))
    assert state_of(e) == StepStatus.NEEDS_CONFIRMATION
    out = feed(e, tl().add("attach", 2.0).add("flip", 2.0))
    assert not any(o.credited for o in out) and state_of(e) == StepStatus.NEEDS_CONFIRMATION
    assert "can't track this step by camera" in e.core.guidance.message


def test_unordered_group_switches_focus_to_the_matching_sibling():
    p = plan(step(1, "pick up", order_group="g"), step(2, "push", order_group="g"),
             step(3, "flip", prerequisites=[1, 2]))
    e = started(p)
    out = feed(e, tl().add("push", 1.0))
    assert e.core.current_step_id == 2 and state_of(e, 2) == StepStatus.APPEARS_COMPLETE
    assert state_of(e, 1) == StepStatus.PENDING
    assert "focus_switch" in guidance_kinds(out)
    assert "any order" in e.core.guidance.message and "appears to be finished" in e.core.guidance.message
    e.confirm()
    assert e.core.current_step_id == 1                             # the other group member is next, not step 3


def test_prerequisites_hold_back_later_steps():
    p = plan(step(1, "pick up"), step(2, "push"), step(3, "flip", prerequisites=[1, 2]))
    e = started(p)
    feed(e, tl().add("pick up", 1.0))
    e.confirm()
    assert e.core.current_step_id == 2                             # 3 is not available until 2 is done


# ---- determinism, timestamps -------------------------------------------------------------------------------
def test_same_stream_gives_identical_decisions():
    def run():
        e = started()
        t = tl().add("pick up", 1.0).idle(0.5).add("rotate", 1.6).add("align", 0.4, confidence=0.3).add("align", 1.0)
        return [(o.decision, o.credited, o.guidance.message if o.guidance else None) for o in feed(e, t)]
    assert run() == run()


def test_decreasing_timestamps_are_rejected_without_side_effects():
    e = started()
    obs = tl().add("pick up", 1.0).drain()
    e.observe_many(obs)
    before = e.state()
    with pytest.raises(InvalidObservation):
        e.observe(Timeline(t0=0.0).add("pick up", 0.2).observations[0])
    assert e.state() == before


def test_batch_with_a_bad_timestamp_applies_nothing():
    e = started()
    good = tl().add("pick up", 0.5).drain()
    bad = good[:2] + [good[0]]
    with pytest.raises(InvalidObservation):
        e.observe_many(bad)
    assert e.observations.total == 0


def test_every_decision_carries_a_reason():
    e = started()
    out = feed(e, tl().add("pick up", 1.0).idle(0.4).add("rotate", 1.6).add("other", 1.0).add("align", 1.0, 0.3))
    assert all(o.reason for o in out)
    assert all(o.guidance.reason for o in out if o.guidance)
