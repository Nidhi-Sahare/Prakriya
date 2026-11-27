import pytest

from prakriya.assembly.config import EngineConfig
from prakriya.assembly.matcher import (MatchKind, ObsClass, RunTracker, classify, frontier, is_trackable, match,
                                       new_counts, satisfied)
from prakriya.schemas import Observation, Severity, Uncertainty
from tests.product.helpers import ea, step

CFG = EngineConfig()


def ob(verb="attach", conf=0.9, t=0.0, q=1.0, ru=None):
    return Observation(t=t, verb=verb, confidence=conf, tracking_quality=q,
                       runner_up_verb=ru[0] if ru else None, runner_up_confidence=ru[1] if ru else None)


@pytest.mark.parametrize("o,expected", [
    (ob(), ObsClass.ACTION),
    (ob(conf=0.3), ObsClass.LOW_CONFIDENCE),
    (ob(q=0.2), ObsClass.LOW_TRACKING),
    (ob("none"), ObsClass.IDLE),
    (ob("other"), ObsClass.UNKNOWN),
    (ob(conf=0.6, ru=("rotate", 0.5)), ObsClass.AMBIGUOUS),
    (ob(conf=0.9, ru=("rotate", 0.3)), ObsClass.ACTION),
])
def test_classify(o, expected):
    assert classify(o, CFG)[0] == expected


def test_classification_thresholds_are_configurable():
    strict = EngineConfig(min_confidence=0.95)
    assert classify(ob(conf=0.9), strict)[0] == ObsClass.LOW_CONFIDENCE


def run(verbs_conf, cfg=CFG, dt=0.16):
    tr, events, t = RunTracker(), [], 0.0
    for verb, conf in verbs_conf:
        o = ob(verb, conf, t)
        events.append(tr.feed(classify(o, cfg)[0], o, cfg))
        t += dt
    return events


def test_one_run_is_one_occurrence_not_many():
    ev = run([("attach", 0.9)] * 20)
    flat = [e for es in ev for e in es]
    assert flat.count("occurrence") == 1 and flat.count("sustained") == 1
    assert ev[2] == ["occurrence"] and ev[7] == ["sustained"]


def test_short_run_is_no_occurrence():
    assert not any(run([("attach", 0.9)] * 2))


def test_idle_separates_two_occurrences():
    ev = run([("attach", 0.9)] * 4 + [("none", 0.9)] * 2 + [("attach", 0.9)] * 4)
    assert [e for es in ev for e in es].count("occurrence") == 2


def test_low_confidence_flicker_does_not_break_a_run_or_count():
    ev = run([("attach", 0.9), ("attach", 0.3), ("attach", 0.9), ("attach", 0.3), ("attach", 0.9)])
    # only 3 usable observations of attach -> exactly one occurrence, reached at the third usable one
    assert [e for es in ev for e in es] == ["occurrence"]


def test_different_verb_ends_run():
    ev = run([("attach", 0.9)] * 2 + [("push", 0.9)] * 2 + [("attach", 0.9)] * 2)
    assert not any(ev)


def test_long_gap_ends_run():
    tr, cfg = RunTracker(), CFG
    for t in (0.0, 0.16):
        tr.feed(ObsClass.ACTION, ob("attach", t=t), cfg)
    o = ob("attach", t=5.0)
    assert tr.feed(ObsClass.ACTION, o, cfg) == [] and tr.count == 1


def test_correction_threshold_must_not_be_below_occurrence_threshold():
    with pytest.raises(ValueError):
        EngineConfig(min_run_observations=5, correction_min_run_observations=3)


def test_match_ordered_credit_and_out_of_order():
    s = step(1, "align", "attach")
    c = new_counts(s)
    assert match(s, c, "align").kind == MatchKind.CREDIT
    m = match(s, c, "attach")
    assert m.kind == MatchKind.OUT_OF_ORDER and m.blocking_index == 0
    c[0] = 1
    assert match(s, c, "attach").kind == MatchKind.CREDIT
    assert match(s, c, "align").kind == MatchKind.EXTRA
    assert match(s, c, "flip").kind == MatchKind.NO_MATCH


def test_match_unordered_accepts_any_order():
    s = step(1, "align", "attach", actions_ordered=False)
    assert match(s, new_counts(s), "attach").kind == MatchKind.CREDIT


def test_match_alternatives():
    s = step(1, ea("spin", alternatives=["tighten"]))
    assert match(s, new_counts(s), "tighten").kind == MatchKind.CREDIT


def test_optional_actions_do_not_block_or_count_for_completion():
    s = step(1, ea("align", optional=True), "attach")
    c = new_counts(s)
    assert frontier(s, c) == 1
    assert match(s, c, "attach").kind == MatchKind.CREDIT      # optional align is not required first
    c[1] = 1
    assert satisfied(s, c)


def test_repeat_count_multiplies_requirement():
    s = step(1, "spin", repeat_count=4)
    c = [3]
    assert not satisfied(s, c)
    c = [4]
    assert satisfied(s, c)


def test_trackability():
    assert is_trackable(step(1, "attach"))
    assert not is_trackable(step(1))
    assert not is_trackable(step(1, ea("attach", optional=True)))
    blocked = step(1, "attach", uncertainty=[Uncertainty(field="x", reason="unreadable", severity=Severity.BLOCKING)])
    assert not is_trackable(blocked)
