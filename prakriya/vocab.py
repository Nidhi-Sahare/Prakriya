"""Action vocabulary: the bridge between manual language and what the perception model can report.

The trained PAPNet verb head predicts exactly the 14 classes in ``MODEL_VERBS`` (see the checkpoint's
``meta["verbs"]``). A manual says things like "screw", "connect" or "turn over". ``normalize_action`` maps
manual wording onto model verbs so an assembly step can state which observable actions it expects.

Honest limits: a verb says *what motion* was seen, not which part was handled or whether a joint is correct.
Several manual words are genuinely ambiguous ("screw" may be ``spin`` or ``tighten``), so a word can map to
more than one verb and the matcher must treat them as alternatives.
"""
from __future__ import annotations

import re
from typing import Iterable, Sequence

# Must match the trained checkpoints (checked at load time by ``check_verbs_match``).
MODEL_VERBS: tuple[str, ...] = (
    "none", "align", "attach", "flip", "insert", "lay down", "other", "pick up", "position", "push", "rotate",
    "slide", "spin", "tighten",
)
# Verbs that carry meaning for step matching ("none" and "other" are not evidence of a specific action).
ACTION_VERBS: tuple[str, ...] = tuple(v for v in MODEL_VERBS if v not in ("none", "other"))

# manual word / phrase -> model verbs it may correspond to (ordered by how likely, most likely first).
_SYNONYMS: dict[str, tuple[str, ...]] = {
    "align": ("align",), "line up": ("align",), "match": ("align",),
    "attach": ("attach",), "connect": ("attach",), "join": ("attach",), "fasten": ("attach", "tighten"),
    "fit": ("attach", "insert"), "mount": ("attach",), "secure": ("tighten", "attach"), "fix": ("attach",),
    "flip": ("flip",), "turn over": ("flip",), "turn the": ("flip", "rotate"), "invert": ("flip",),
    "insert": ("insert",), "push in": ("insert", "push"), "hammer": ("insert", "push"), "tap": ("insert",),
    "lay down": ("lay down",), "put down": ("lay down",), "lay": ("lay down",), "set down": ("lay down",),
    "pick up": ("pick up",), "take": ("pick up",), "grab": ("pick up",), "lift": ("pick up",),
    "get": ("pick up",), "hold": ("pick up",),
    "position": ("position",), "place": ("position",), "put": ("position",), "set": ("position",),
    "push": ("push",), "press": ("push",),
    "rotate": ("rotate",), "turn": ("rotate",),
    "slide": ("slide",), "slip": ("slide",),
    "spin": ("spin",), "screw": ("spin", "tighten"), "twist": ("spin", "rotate"),
    "tighten": ("tighten",), "torque": ("tighten",),
}
# Longest phrases first so "turn over" wins over "turn".
_PHRASES = sorted(_SYNONYMS, key=len, reverse=True)
_PATTERNS = [(p, re.compile(r"\b" + re.escape(p) + r"(?:s|es|ed|ing)?\b")) for p in _PHRASES]


def normalize_action(text: str) -> list[str]:
    """Return the model verbs suggested by a piece of manual text, in order of first appearance, no duplicates.

    Unknown wording yields an empty list: the caller must flag the step as uncertain, never guess.
    """
    low = " ".join(str(text).lower().split())
    hits: list[tuple[int, str]] = []
    used: list[tuple[int, int]] = []
    for phrase, pat in _PATTERNS:
        for m in pat.finditer(low):
            if any(m.start() < e and s < m.end() for s, e in used):
                continue                      # already covered by a longer phrase
            used.append((m.start(), m.end()))
            for rank, verb in enumerate(_SYNONYMS[phrase]):
                hits.append((m.start() + rank * 1000, verb))
    out: list[str] = []
    for _, verb in sorted(hits):
        if verb not in out:
            out.append(verb)
    return out


def check_verbs_match(checkpoint_verbs: Sequence[str]) -> None:
    """Raise if a checkpoint's verb list differs from ``MODEL_VERBS`` (indices would silently shift)."""
    if tuple(checkpoint_verbs) != MODEL_VERBS:
        raise ValueError(f"checkpoint verbs {list(checkpoint_verbs)} differ from the product vocabulary "
                         f"{list(MODEL_VERBS)}; update prakriya.vocab deliberately before using this model")


def is_known_verb(verb: str, allowed: Iterable[str] = MODEL_VERBS) -> bool:
    return verb in set(allowed)
