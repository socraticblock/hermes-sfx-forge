"""Interpret a small, explicit vocabulary for recorded footsteps, without inference."""

from __future__ import annotations

import re
import unicodedata

_MAX_CHARS = 320
_STEPS = {"step", "steps", "footstep", "footsteps", "footfall", "footfalls"}
_GAITS = {"walk": "walk", "walks": "walk", "walking": "walk",
          "run": "run", "runs": "run", "running": "run"}
_MATERIALS = {"gravel": "gravel", "stone": "stone", "wood": "wood", "wooden": "wood"}
# Only remove request wrappers, not arbitrary verbs, adjectives or negation.
_WRAPPER = re.compile(
    r"^(?:please |i (?:need|want|would like) |(?:can|could) (?:i (?:have|get)|you) |"
    r"(?:give|find|make|generate|render|preview)(?: me)? )"
)
_GLUE = {"a", "an", "the", "some", "on", "across", "over", "of", "at", "pace",
         "floor", "flooring", "surface", "sound", "sounds", "effect", "effects", "sfx",
         "please"}
_NEGATION = {"no", "not", "without", "except", "excluding", "avoid", "never", "neither"}
_NUMBERS = {"one", "two", "three", "four", "five", "six", "seven", "eight", "nine",
            "ten", "single", "double", "pair", "couple", "few", "several", "dozen"}


def interpret_request(text: str) -> dict:
    """Extract action, material and optional gait. Never use partials to select audio.

    This is an intent, not evidence that matching recordings exist. Unsupported
    qualifiers, counts, negation, or multiple targets must not silently fall back.
    """
    result = {"status": "needs-clarification", "action": None, "material": None,
              "gait": None, "reasons": []}
    reasons = result["reasons"]
    if not isinstance(text, str) or not text.strip() or len(text) > _MAX_CHARS:
        reasons.append(f"Provide one sound request of 1–{_MAX_CHARS} characters.")
        return result
    line = " ".join(unicodedata.normalize("NFKC", text).lower().split())
    # Final punctuation is conversational. Internal logical operators, punctuation
    # or extra sentences could change intent; don't discard them.
    line = line.rstrip(".!?").strip()
    if not re.fullmatch(r"[a-z0-9 ]+", line):
        reasons.append("Use one plain English sound request without alternatives or special notation.")
        return result
    while (match := _WRAPPER.match(line)):
        line = line[match.end():]
    words = line.split()
    if set(words) & _NEGATION:
        reasons.append("Exclusions are not supported; state only the sound you want.")
        return result

    gaits = {_GAITS[word] for word in words if word in _GAITS}
    surfaces = {_MATERIALS[word] for word in words if word in _MATERIALS}
    if gaits or set(words) & _STEPS:
        result["action"] = "step"
    else:
        reasons.append("No supported action identified; this version understands footsteps.")
    if len(surfaces) == 1:
        result["material"] = next(iter(surfaces))
    elif surfaces:
        reasons.append("Multiple surfaces specified; request one surface at a time.")
    else:
        reasons.append("Specify a supported surface: gravel, stone or wood.")
    if len(gaits) == 1:
        result["gait"] = next(iter(gaits))
    elif gaits:
        reasons.append("Both walking and running specified; request one gait at a time.")

    unknown = dict.fromkeys(word for word in words if word not in _STEPS
                            and word not in _GAITS and word not in _MATERIALS and word not in _GLUE)
    counts = [word for word in unknown if word.isdigit() or word in _NUMBERS]
    if counts:
        reasons.append("Requested counts or quantities are not supported.")
        for word in counts:
            del unknown[word]
    if unknown:
        reasons.append("Unrecognized or unsupported words: " + ", ".join(unknown) + ".")
    if not reasons:
        result["status"] = "understood"
    elif len(surfaces) == 1 and (result["action"] == "step" or set(words) & {"boot", "boots", "shoe", "shoes"}):
        surface = next(iter(surfaces))
        pace = {"walk": "Walking ", "run": "Running "}.get(next(iter(gaits), None), "") if len(gaits) <= 1 else ""
        if len(gaits) <= 1 and not counts:
            result["suggested_request"] = {"description": f"{pace}footsteps on {surface}",
                                           "drops_unverified_details": True}
    return result



def structured_intent(action, material, gait=None):
    """Identify an exact request without natural-language tokenization."""
    result = {"status": "needs-clarification", "action": action, "material": material,
              "gait": gait, "reasons": []}
    if action not in ("step", "latch"):
        result["reasons"].append("Use step for footsteps or latch for a one-shot mechanical release.")
    if action == "latch" and gait is not None:
        result["reasons"].append("A latch release is a one-shot; do not specify a gait.")
    if not isinstance(material, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,39}", material):
        result["reasons"].append("Use the exact material ID from studio-catalog.")
    if gait not in (None, "walk", "run"):
        result["reasons"].append("Specify walk or run, or omit gait to use the curated default.")
    if not result["reasons"]:
        result["status"] = "understood"
    return result
