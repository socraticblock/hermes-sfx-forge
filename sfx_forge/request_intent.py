"""Interpret a small, explicit vocabulary for offline sound requests."""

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
_UNSUPPORTED_WEAPONS = {"blade", "sword", "hatchet", "axe", "mace", "bow", "shortbow",
                        "arrow", "staff", "spell", "magic", "archery", "weapon"}
_NEGATION = {"no", "not", "without", "except", "excluding", "avoid", "never", "neither"}
_NUMBERS = {"one", "two", "three", "four", "five", "six", "seven", "eight", "nine",
            "ten", "single", "double", "pair", "couple", "few", "several", "dozen"}


_GATE = {"gate", "gates", "slab", "slabs", "portcullis"}
_CHEST = {"chest", "chests"}
_LATCH = {"lever", "levers", "latch", "latches"}
_OPEN = {"open", "opens", "opening"}
_RISE = {"rise", "rises", "rising", "lift", "lifting", "up", "upward", "upwards"}
_LOWER = {"lower", "lowers", "lowering", "down", "downward", "downwards"}
_SLIDE = {"sideways", "sideward", "laterally"}
_LIFT_TERMS = {"slide", "slides", "sliding", "moving"}
_RELEASE = {"pull", "pulls", "pulling", "release", "releases", "releasing"}
_MATERIAL_BY_MECHANISM = {"stone": "stone", "wood": "wood", "wooden": "wood",
                          "metal": "metal", "metallic": "metal", "iron": "iron"}
_WEIGHTS = {"heavy", "light"}
_AUX = {"is", "through", "into", "ceiling", "overhead"}
ONE_SHOTS = ("latch", "chest-open", "gate-rise", "gate-lower", "gate-slide")


def _mechanism(words, result):
    tokens, reasons = set(words), result["reasons"]
    families = [family for family in (_GATE, _CHEST, _LATCH) if family & tokens]
    if len(families) != 1 or tokens & (_STEPS | set(_GAITS)):
        reasons.append("Request one action: a gate moving, a chest opening or a lever pull.")
        return result
    family = families[0]
    materials = {_MATERIAL_BY_MECHANISM[w] for w in tokens & _MATERIAL_BY_MECHANISM.keys()}
    if len(materials) == 1:
        result["material"] = next(iter(materials))
    elif not materials and family == _LATCH:
        # Do not assume a mixed material when the request specifies one.
        result["material"] = "metal"
        result["material_defaulted"] = True
    else:
        reasons.append("Specify one material, such as stone, wood or metal.")
    legal = family | _GLUE | set(_MATERIAL_BY_MECHANISM)
    if family == _GATE:
        legal |= _OPEN | _RISE | _LOWER | _SLIDE | _LIFT_TERMS | _WEIGHTS | _AUX
        weights = tokens & _WEIGHTS
        if len(weights) == 1:
            result["weight"] = next(iter(weights))
        elif weights:
            reasons.append("Choose heavy or light, not both.")
        motions = [name for name, terms in (("gate-rise", _RISE), ("gate-lower", _LOWER),
                                             ("gate-slide", _SLIDE)) if tokens & terms]
        if len(motions) == 1:
            result["action"] = motions[0]
            if tokens & {"ceiling", "overhead"} and motions[0] != "gate-rise":
                reasons.append("Overhead seating conflicts with the requested direction.")
        elif motions:
            reasons.append("Specify one gate direction.")
        else:
            reasons.append("Which way does the gate move?")
            if len(materials) == 1 and len(weights) <= 1 and tokens <= legal:
                prefix = " ".join([*(weights or []), result["material"], "gate"])
                result["request_options"] = [f"{prefix} rising", f"{prefix} sliding sideways",
                                             f"{prefix} lowering"]
    else:
        verbs = _OPEN if family == _CHEST else _RELEASE
        legal |= verbs
        result["action"] = "chest-open" if family == _CHEST else "latch"
        if not tokens & verbs:
            reasons.append("Specify the action: opening a chest or pulling or releasing a latch.")
    extras = list(dict.fromkeys(w for w in words if w not in legal))
    if extras:
        reasons.append("Unrecognized or unsupported words: " + ", ".join(extras) + ".")
    if not reasons:
        result["status"] = "understood"
    return result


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

    if set(words) & _UNSUPPORTED_WEAPONS:
        result["status"] = "unsupported"
        reasons.append("Weapon and spell requests are not searchable here. Use a prepared Foley recipe for these cues.")
        return result

    if set(words) & (_GATE | _CHEST | _LATCH):
        return _mechanism(words, result)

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



def structured_intent(action, material, gait=None, weight=None):
    """Identify an exact request without natural-language tokenization."""
    result = {"status": "needs-clarification", "action": action, "material": material,
              "gait": gait, "reasons": []}
    if action not in ("step", *ONE_SHOTS):
        result["reasons"].append("Use a supported action ID: step, " + ", ".join(ONE_SHOTS) + ".")
    if action in ONE_SHOTS and gait is not None:
        result["reasons"].append("Mechanical sounds are one-shots; do not specify a gait.")
    if weight is not None:
        result["weight"] = weight
        if action not in ("gate-rise", "gate-lower", "gate-slide") or weight not in ("heavy", "light"):
            result["reasons"].append("Weight must be heavy or light, and only applies to a gate.")
    if not isinstance(material, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,39}", material):
        result["reasons"].append("Use the exact material ID from studio-catalog.")
    if gait not in (None, "walk", "run"):
        result["reasons"].append("Specify walk or run, or omit gait to use the curated default.")
    if not result["reasons"]:
        result["status"] = "understood"
    return result
