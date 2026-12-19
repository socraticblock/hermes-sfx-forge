import pytest

from sfx_forge.request_intent import interpret_request


@pytest.mark.parametrize(("text", "material", "gait"), [
    ("footsteps on gravel", "gravel", None),
    ("GRAVEL footfalls!", "gravel", None),
    ("Please give me the sound of walking on a stone floor.", "stone", "walk"),
    ("Could you find me running footsteps on wood?", "wood", "run"),
    ("I would like footsteps on a wooden floor", "wood", None),
    ("a walk across gravel", "gravel", "walk"),
    ("wooden floor steps", "wood", None),
])
def test_positive(text, material, gait):
    assert interpret_request(text) == {
        "status": "understood", "action": "step", "material": material, "gait": gait, "reasons": []}


@pytest.mark.parametrize("text", [
    "footsteps", "footsteps on stone or gravel", "walking and running on wood",
    "gravelling footsteps", "woodwind running", "footsteps on pebbles",
    "heavy boots walking on wet stone", "footsteps on gravel, not wood", "no gravel footsteps",
    "sprint on gravel", "99 steps on stone",
    "three gravel footsteps", "footsteps on gravel x3", "give me a few samples of gravel steps",
    "stone steps plus reverb", "footsteps on gravel/stone", "running on snowy gravel",
    "", "   ", None, "x" * 321,
])
def test_fail_closed(text):
    result = interpret_request(text)
    assert result["status"] == "needs-clarification"
    assert result["reasons"]


def test_unstated_gait_and_unidentified_surface_are_not_guessed():
    assert interpret_request("footsteps on clay")["material"] is None
    assert interpret_request("footsteps")["gait"] is None
    assert interpret_request("walking over stone and wood")["material"] is None
    assert interpret_request("walking or running on gravel")["gait"] is None
    assert interpret_request("not gravel footsteps")["material"] is None


def test_rejected_extra_requirements_are_explained():
    reasons = " ".join(interpret_request("two footsteps on wet gravel")["reasons"])
    assert "counts" in reasons and "wet" in reasons


@pytest.mark.parametrize(("text", "action", "material"), [
    ("heavy stone gate rising", "gate-rise", "stone"),
    ("metal gate lowering", "gate-lower", "metal"),
    ("wooden gate sliding sideways", "gate-slide", "wood"),
    ("pull the lever", "latch", "metal"),
    ("opening a wooden chest", "chest-open", "wood"),
])
def test_mechanical_intent_is_distinct(text, action, material):
    result = interpret_request(text)
    assert result["status"] == "understood"
    assert (result["action"], result["material"]) == (action, material)


def test_ambiguous_gate_has_choices_preserving_weight():
    result = interpret_request("heavy stone gate opens")
    assert result["status"] == "needs-clarification"
    assert [interpret_request(x)["action"] for x in result["request_options"]] == [
        "gate-rise", "gate-slide", "gate-lower"]
    assert all(interpret_request(x)["weight"] == "heavy" for x in result["request_options"])


@pytest.mark.parametrize("text", [
    "gate opening", "stone gate rising and lowering", "pull the lever then open the wooden chest",
    "metal gate rises without a thud", "squeaky heavy stone gate opens", "wooden chest closing",
    "stone gate sliding sideways into the ceiling",
])
def test_mechanical_intent_does_not_drop_conflicting_details(text):
    assert interpret_request(text)["status"] == "needs-clarification"


@pytest.mark.parametrize("text", ["sword impact on stone", "bow release then footsteps on gravel",
                                  "light mace hit", "basic staff cast"])
def test_unsupported_weapon_requests_are_not_treated_as_ambiguous(text):
    result = interpret_request(text)
    assert result["status"] == "unsupported"
    assert result["action"] is None and "not searchable" in result["reasons"][0]
