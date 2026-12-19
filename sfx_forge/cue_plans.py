"""Curated sound-design briefs. These choices are not approved or rendered assets."""

from copy import deepcopy

PLANS = {
    "stone-step": {
        "goal": "Hear a foot settle onto stone, not a generic hit or an indoor echo.",
        "trigger": "Existing foot contact",
        "approach": "recorded",
        "parts": ["dry sole contact", "optional faint real grit"],
        "variants": [
            ("Clean tread", "Compare the best recorded takes without an added bed."),
            ("Grit underfoot", "Add quiet recorded grit only where the surface looks loose."),
        ],
        "reject_if": "It sounds like a repeated click, an indoor room, or a heavier character.",
    },
    "blade-swing": {
        "goal": "Hear the motion and perceived size without hearing a hit that never happened.",
        "trigger": "Visible swing, independent of impact",
        "approach": "recorded or hybrid",
        "parts": ["short recorded air or fabric attack", "optional controlled low air body"],
        "variants": [
            ("Quick cut", "A short close pass that reads during fast, repeated moves."),
            ("Heavier sweep", "A broader air shape only for a visibly heavier animation."),
        ],
        "reject_if": "It suggests contact on a miss, sounds like a laser, or masks the actual hit.",
    },
    "bow-release": {
        "goal": "Make the release confirm the shot; leave flight and impact to their own cues.",
        "trigger": "Existing release frame",
        "approach": "recorded or hybrid",
        "parts": ["short recorded snap or creak", "optional tuned resonant tail"],
        "variants": [
            ("Dry snap", "A clean release that stays legible in a busy scene."),
            ("Taut texture", "A little more vibration for a visibly weightier bow, not a louder default."),
        ],
        "reject_if": "It chirps, sounds like a projectile hit, or becomes tiring at actual attack cadence.",
    },
    "arcane-burst": {
        "goal": "Make charge, release and contact distinct, but recognizable as one spell.",
        "trigger": "Existing charge, cast and impact events; never invent a hit",
        "approach": "hybrid or synthesized",
        "parts": ["a rising texture for charge", "a clear dry release", "a short related colored tail"],
        "variants": [
            ("Clean release", "A tight bright shape with an early stop, for frequent casts."),
            ("Resonant release", "Same leading edge; only the tail opens up for a rarer cast."),
            ("Textured release", "Same timing and loudness; replace smooth tone with a subtle material texture."),
        ],
        "reject_if": "Charge and impact blur together or a long tail masks cues during repeated casting.",
    },
}


def cue_names():
    return sorted(PLANS)


def cue_plan(name):
    plan = deepcopy(PLANS[name])
    plan["variants"] = [{"name": name, "reason": reason} for name, reason in plan["variants"]]
    return {"cue": name, "status": "design-only; no audio rendered", **plan}
