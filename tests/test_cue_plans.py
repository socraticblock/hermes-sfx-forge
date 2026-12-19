import json

from sfx_forge.cli import main
from sfx_forge.cue_plans import cue_names, cue_plan


def test_cue_plan_cli_is_curated_and_not_rendered(capsys):
    assert main(["cue-plan","arcane-burst","--json"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "design-only; no audio rendered"
    assert result["approach"] == "hybrid or synthesized"
    assert len(result["variants"]) == 3
    assert len({v["reason"] for v in result["variants"]}) == 3


def test_cue_plan_does_not_change_global_presets_when_edited():
    for name in cue_names():
        plan = cue_plan(name)
        plan["parts"].clear()
        assert cue_plan(name)["parts"]
