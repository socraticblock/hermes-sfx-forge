import json

import numpy as np
import pytest
from scipy.io import wavfile

from sfx_forge.cli import main
from sfx_forge.core import RequestRejected
from sfx_forge.request_workflow import handle_request


def fixture(root):
    import hashlib
    library = root / "library"
    src = root / "sources"
    library.mkdir()
    src.mkdir()
    wav = src / "take.wav"
    t = np.arange(60000)/48000
    wavfile.write(wav, 48000, (2000*np.sin(2*np.pi*(150*t+60*t*t))).astype(np.int16))
    meta = {"title":"Numerical fixture", "author":"Fixture",
            "url":"https://example.com/footsteps", "license":"CC0-1.0",
            "license_url":"https://creativecommons.org/publicdomain/zero/1.0/",
            "kind":"recorded", "sha256":hashlib.sha256(wav.read_bytes()).hexdigest()}
    recipe = {"format":"recorded-foley-recipe-v1","event":"gravel-walk","sources":{"take":meta},
              "takes":[{"id":f"take-{i}","layers":[{"source":"take","first":x,"end":x+12000,
                        "offset_ms":0,"gain_db":0}]} for i,x in enumerate((0,15000,35000))]}
    index = {"format":"recorded-foley-request-library-v1",
             "sets":[{"id":"gravel-walk","action":"step","material":"gravel","gait":"walk",
                      "folder":"sources","default":True,"reason":"Three consecutive outdoor gravel contacts."}]}
    (library/"manifest.json").write_text(json.dumps(index))
    (src/"manifest.json").write_text(json.dumps(recipe))
    return library,src,index,recipe


def test_cli_from_plain_request_to_three_credited_wavs(tmp_path,capsys):
    fixture(tmp_path)
    args=["studio","I want footsteps on gravel","--root",str(tmp_path),"--library","library","--json"]
    assert main(args) == 0
    plan=json.loads(capsys.readouterr().out)
    assert plan["status"]=="planned" and "curated walk set" in plan["assumptions"][0]
    assert main(args+["--folder","out"])==0
    result=json.loads(capsys.readouterr().out)
    assert result["status"]=="rendered" and len(result["manifest"]["takes"])==3
    assert len(list((tmp_path/"out").glob("*.wav")))==3
    assert result["manifest"]["sources"]["take"]["author"]=="Fixture"


@pytest.mark.parametrize("description,status",[
    ("running footsteps on gravel","no-match"),
    ("footsteps on stone","no-match"),
    ("footsteps on gravel and wood","needs-clarification"),
    ("quiet footsteps on gravel","needs-clarification"),
])
def test_refuses_substitution(tmp_path,description,status):
    fixture(tmp_path)
    r=handle_request(description,library="library",root=tmp_path,folder="out")
    assert r["status"]==status and not (tmp_path/"out").exists()


def test_competing_defaults_do_not_pick_by_accident(tmp_path):
    library,_,index,_=fixture(tmp_path)
    index["sets"].append(dict(index["sets"][0],id="other-gravel-walk"))
    (library/"manifest.json").write_text(json.dumps(index))
    r=handle_request("footsteps on gravel",library="library",root=tmp_path,folder="out")
    assert r["status"]=="needs-clarification" and not (tmp_path/"out").exists()


def test_different_gains_are_not_distinct_contacts(tmp_path):
    _,src,_,recipe=fixture(tmp_path)
    recipe["takes"][1]["layers"][0].update(first=0,end=12000,gain_db=-6)
    (src/"manifest.json").write_text(json.dumps(recipe))
    with pytest.raises(RequestRejected,match="separate source ranges"):
        handle_request("footsteps on gravel",library="library",root=tmp_path,folder="out")
    assert not (tmp_path/"out").exists()

def test_missing_gait_does_not_implicitly_choose_running(tmp_path):
    library,_,index,_=fixture(tmp_path)
    index["sets"][0].update(gait="run", default=False)
    (library/"manifest.json").write_text(json.dumps(index))
    r=handle_request("footsteps on gravel",library="library",root=tmp_path,folder="out")
    assert r["status"]=="needs-clarification" and r["selected"] is None
    assert not (tmp_path/"out").exists()


def test_gate_recipe_never_replaces_a_different_action_or_exact_take(tmp_path):
    library, src, index, recipe = fixture(tmp_path)
    a, b = [r["layers"][0] for r in recipe["takes"][:2]]
    gate = {"id":"stone-rise","action":"gate-rise","material":"stone","gait":None,
            "weight":"heavy","kind":"recorded-recipe","folder":"sources","default":True,
            "reason":"Recorded scrape and separate end contact."}
    index["sets"].append(gate)
    recipe.update(event="stone-rise",takes=[{"id":"rise","layers":[a,dict(b,offset_ms=1030)]}])
    (library/"manifest.json").write_text(json.dumps(index))
    (src/"manifest.json").write_text(json.dumps(recipe))
    args=dict(library="library",root=tmp_path)
    rendered=handle_request("heavy stone gate rising",audition=True,**args)
    assert rendered["status"]=="rendered" and rendered["match_kind"]=="recorded-recipe"
    assert len(rendered["manifest"]["takes"][0]["layers"])==2
    assert handle_request("stone chest opening",**args)["status"]=="no-match"
    assert handle_request("light stone gate rising",**args)["status"]=="no-match"
    index["sets"].append(dict(gate,id="actual-lift",kind="recording",default=False,folder="not-installed"))
    (library/"manifest.json").write_text(json.dumps(index))
    plan=handle_request("heavy stone gate rising",**args)
    assert plan["match_kind"]=="recording" and plan["selected"]["id"]=="actual-lift"
    assert plan["availability"]=="not-checked"

    unavailable=handle_request("heavy stone gate rising",audition=True,**args)
    assert unavailable["status"]=="unavailable" and unavailable["availability"]=="missing-pack"
