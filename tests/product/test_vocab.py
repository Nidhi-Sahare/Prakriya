import pytest

from prakriya.vocab import ACTION_VERBS, MODEL_VERBS, check_verbs_match, normalize_action


def test_model_verbs_match_checkpoint_order():
    # order taken from runs/full/papnet/seed_0/best.pt meta["verbs"]
    assert MODEL_VERBS[0] == "none" and len(MODEL_VERBS) == 14
    assert "none" not in ACTION_VERBS and "other" not in ACTION_VERBS


def test_check_verbs_match():
    check_verbs_match(list(MODEL_VERBS))
    with pytest.raises(ValueError):
        check_verbs_match(list(reversed(MODEL_VERBS)))


@pytest.mark.parametrize("text,expected", [
    ("Align the holes of panel A with panel B", ["align"]),
    ("Take panels A and B, align the holes and connect them with the four screws", ["pick up", "align", "attach"]),
    ("Turn over the table", ["flip"]),
    ("Screw the leg into the table top", ["spin", "tighten"]),
    ("Hammer the dowels in", ["insert", "push"]),
    ("Put down the panel", ["lay down"]),
])
def test_normalize_action(text, expected):
    got = normalize_action(text)
    for verb in expected:
        assert verb in got, (text, got)


def test_phrase_beats_word_and_unknown_is_empty():
    assert normalize_action("turn over the shelf")[0] == "flip"
    assert "rotate" not in normalize_action("turn over the shelf")
    assert normalize_action("Admire your work") == []
    assert normalize_action("") == []
