"""Agent listening handoffs: never approve a different session or an ambiguous reply."""
import json
from pathlib import Path
from zipfile import ZipFile

import pytest

from tests.test_game_export import bank  # same recorded-bank fixture as the exporter
from sfx_forge.review_session import prepare_session, resolve_session


def make(tmp_path, bank, name="s", multi=False, cue="dry"):
    trace, _, old, _, _, kwargs = bank
    if not multi:
        data = json.loads(trace.read_text())
        data["events"][1]["material"] = "unknown"
        data["events"] += [{**data["events"][0], "at_ms": t} for t in (300, 700)]
        trace = tmp_path / "single.json"
        trace.write_text(json.dumps(data))
    return prepare_session(trace, reference=old / "preview.wav", cue=cue, out=tmp_path / name, **kwargs)


@pytest.mark.parametrize("which", ["candidate", "reference", "neither"])
def test_resolve(tmp_path, bank, which):
    got = make(tmp_path, bank)
    dest = Path(got["session_dir"])
    state = json.loads((dest / "session.json").read_text())
    order = state["snapshot"]["order"]
    spoken = "neither" if which == "neither" else ("the first one", "second")[order.index(which)]
    target = tmp_path / "delivery.zip"
    if which == "candidate":
        with pytest.raises(ValueError, match="explicit output"):
            resolve_session(dest, choice=spoken, expected_session=got["session_id"])
    result = resolve_session(dest, choice=spoken, expected_session=got["session_id"], bundle=target)
    assert result["status"] == {"candidate": "exported", "reference": "keep-current", "neither": "neither"}[which]
    assert json.loads((dest / "resolved.json").read_text()) == result
    assert target.exists() == (which == "candidate")
    if which == "candidate":
        with ZipFile(target) as z:
            cue = json.loads(z.read("cue-map.json"))["cues"]["dry"]
            assert z.read(cue["credits"])
            for take in cue["takes"]:
                assert z.read(take["file"]) == (dest / "review/takes/dry" / Path(take["file"]).name).read_bytes()
    with pytest.raises(ValueError, match="already resolved"):
        resolve_session(dest, choice="neither", expected_session=got["session_id"])


@pytest.mark.parametrize("change", ["phone", "trace", "receipt", "reference", "context", "uncertain"])
def test_fail_closed(tmp_path, bank, change):
    got = make(tmp_path, bank)
    dest = Path(got["session_dir"])
    token, pick = got["session_id"], "neither"
    if change in ("phone", "receipt", "trace"):
        path = {"phone": dest / "phone-review.wav", "receipt": dest / "review/review-receipt.json",
                "trace": tmp_path / "single.json"}[change]
        path.write_bytes(path.read_bytes() + b" ")
    elif change == "reference":
        path = bank[2] / "preview.wav"
        wav = bytearray(path.read_bytes())
        wav[-4] ^= 15
        path.write_bytes(wav)
    elif change == "context":
        token = make(tmp_path, bank, "other")["session_id"]
    else:
        pick = "maybe the second"
    with pytest.raises(ValueError):
        resolve_session(dest, choice=pick, expected_session=token)
    assert not (dest / "resolved.json").exists()


def test_wrong_cue_and_multi_are_not_prepared(tmp_path, bank):
    for multi, cue in [(False, "not-target"), (True, "dry")]:
        with pytest.raises(ValueError, match="exactly one"):
            make(tmp_path, bank, multi=multi, cue=cue)
        assert not (tmp_path / "s").exists()


def test_keep_current_by_name_never_writes_requested_target(tmp_path, bank):
    got = make(tmp_path, bank)
    target = tmp_path / "existing.zip"
    target.write_bytes(b"original")
    result = resolve_session(got["session_dir"], expected_session=got["session_id"],
                             choice="keep-current", bundle=target)
    assert result["bundle"] is None and result["version"] is None
    assert target.read_bytes() == b"original"


def test_unheard_takes_are_not_approved(tmp_path, bank):
    trace, _, old, _, _, kwargs = bank
    data = json.loads(trace.read_text())
    data["events"] = data["events"][:1]
    trace.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="audition every take"):
        prepare_session(trace, reference=old / "preview.wav", cue="dry", out=tmp_path / "s", **kwargs)
    assert not (tmp_path / "s").exists()


def test_cli_to_delivery_and_no_clobber(tmp_path, bank, capsys):
    from sfx_forge.cli import main
    make(tmp_path, bank)
    args = ["studio-review", "prepare", str(tmp_path / "single.json"), "--root", str(tmp_path),
            "--library", "library", "--reference-track", str(bank[2] / "preview.wav"),
            "--cue", "dry", "--out", str(tmp_path / "cli"), "--json"]
    assert main(args) == 0
    got = json.loads(capsys.readouterr().out)
    assert Path(got["phone_preview"]).is_file()
    state = json.loads((tmp_path / "cli/session.json").read_text())
    pick = 1 + state["snapshot"]["order"].index("candidate")
    target = tmp_path / "cli-cue.zip"
    resolve = ["studio-review", "resolve", got["session_dir"], "--expected-session",
               got["session_id"], "--choice", str(pick), "--bundle", str(target), "--json"]
    target.write_bytes(b"original")
    assert main(resolve) != 0
    assert target.read_bytes() == b"original" and not (tmp_path / "cli/resolved.json").exists()
    capsys.readouterr()
    target.unlink()
    assert main(resolve) == 0
    assert json.loads(capsys.readouterr().out)["bundle"] == str(target)


def test_candidate_cannot_claim_session_record_path(tmp_path, bank):
    got = make(tmp_path, bank)
    dest = Path(got["session_dir"])
    info = json.loads((dest / "session.json").read_text())
    version = 1 + info["snapshot"]["order"].index("candidate")
    with pytest.raises(ValueError, match="outside"):
        resolve_session(dest, expected_session=got["session_id"], choice=version,
                        bundle=dest / "resolved.json")
    assert not (dest / "resolved.json").exists()


def test_full_placement_is_required_but_repeat_can_supply_it(tmp_path, bank):
    from sfx_forge.event_workflow import run_events

    trace, _, old, _, _, kwargs = bank
    doc = json.loads(trace.read_text())
    first = doc["events"][0]
    doc["events"] = [{**first, "at_ms": t} for t in (30, 330, 999)]
    trace.write_text(json.dumps(doc))
    args = dict(kwargs, reference=old / "preview.wav")
    with pytest.raises(ValueError, match="complete placement"):
        prepare_session(trace, **args, cue="dry", out=tmp_path / "truncated")
    assert not (tmp_path / "truncated").exists()
    review = tmp_path / "pair"
    result = run_events(trace, **args, output=review)
    pair = result["playback"]["comparison"]["pair_sha256"]
    assert result["playback"]["comparison"]["incomplete_cues"] == ["dry"]
    assert len(result["cues"][0]["fully_presented_takes"]) == 2
    receipt = review / "review-receipt.json"
    with pytest.raises(ValueError, match="does not support approving"):
        run_events(trace, **args, output=tmp_path / "no-choice", approve=["dry"], reviewed=receipt)
    with pytest.raises(ValueError, match="cannot approve a dry bank"):
        run_events(trace, **kwargs, output=tmp_path / "mislabeled", approve=["dry"], reviewed=receipt)
    choice = tmp_path / "candidate.json"
    choice.write_text(json.dumps({"format": "sfx-studio-comparison-choice-v1", "pair_sha256": pair,
                                  "choice": "prefer-candidate"}))
    with pytest.raises(ValueError, match="complete placement"):
        run_events(trace, **args, output=tmp_path / "incomplete", decision=choice,
                   approve=["dry"], reviewed=receipt)
    dry = tmp_path / "dry-only"
    run_events(trace, **kwargs, output=dry)
    run_events(trace, **kwargs, output=tmp_path / "dry-approved",
               approve=["dry"], reviewed=dry / "review-receipt.json")

    # One earlier complete presentation makes a later cropped repeat harmless.
    doc["events"] = [{**first, "at_ms": t} for t in (30, 150, 250, 999)]
    trace.write_text(json.dumps(doc))
    session = prepare_session(trace, **args, cue="dry", out=tmp_path / "complete")
    actual = json.loads((tmp_path / "complete/session.json").read_text())
    pick = actual["snapshot"]["order"].index("candidate") + 1
    assert resolve_session(session["session_dir"], expected_session=session["session_id"], choice=pick,
                           bundle=tmp_path / "complete.zip")["status"] == "exported"


def test_resolve_recovery_is_bound_to_pending_decision_and_destination(tmp_path, bank, monkeypatch):
    from sfx_forge import review_session
    got = make(tmp_path, bank)
    dest = Path(got["session_dir"])
    order = json.loads((dest / "session.json").read_text())["snapshot"]["order"]
    pick = str(order.index("candidate") + 1)
    target = tmp_path / "delivery.zip"
    original, fired = review_session._encode, []

    def interrupt(payload):
        if not fired and isinstance(payload, dict) and "bundle_sha256" in payload:
            fired.append(True)
            raise RuntimeError("simulated interruption after bundle publication")
        return original(payload)

    monkeypatch.setattr(review_session, "_encode", interrupt)
    with pytest.raises(RuntimeError, match="simulated interruption"):
        resolve_session(dest, choice=pick, expected_session=got["session_id"], bundle=target)
    assert target.is_file() and not (dest / "resolved.json").exists()
    published = target.read_bytes()

    with pytest.raises(ValueError, match="pending decision"):
        resolve_session(dest, choice="neither", expected_session=got["session_id"])
    assert not (dest / "resolved.json").exists() and target.read_bytes() == published

    other = tmp_path / "other.zip"
    with pytest.raises(ValueError, match="pending decision"):
        resolve_session(dest, choice=pick, expected_session=got["session_id"], bundle=other)
    assert not other.exists() and not (dest / "resolved.json").exists()

    result = resolve_session(dest, choice=pick, expected_session=got["session_id"], bundle=target)
    assert result["status"] == "exported" and result["bundle"] == str(target)
    assert target.read_bytes() == published
    assert not (dest / ".resolve-pending.json").exists()
    assert json.loads((dest / "resolved.json").read_text()) == result


def test_resolve_recovers_after_interrupted_publication(tmp_path, bank, monkeypatch):
    from sfx_forge import review_session
    got = make(tmp_path, bank)
    dest = Path(got["session_dir"])
    order = json.loads((dest / "session.json").read_text())["snapshot"]["order"]
    pick = str(order.index("candidate") + 1)
    target = tmp_path / "delivery.zip"
    original, fired = review_session._encode, []

    def interrupt(payload):
        if not fired and isinstance(payload, dict) and "bundle_sha256" in payload:
            fired.append(True)
            raise RuntimeError("simulated interruption after bundle publication")
        return original(payload)

    monkeypatch.setattr(review_session, "_encode", interrupt)
    with pytest.raises(RuntimeError, match="simulated interruption"):
        resolve_session(dest, choice=pick, expected_session=got["session_id"], bundle=target)
    assert target.is_file() and not (dest / "resolved.json").exists()
    published = target.read_bytes()
    target.write_bytes(b"someone-else")
    with pytest.raises(ValueError, match="different content"):
        resolve_session(dest, choice=pick, expected_session=got["session_id"], bundle=target)
    assert target.read_bytes() == b"someone-else" and not (dest / "resolved.json").exists()
    target.write_bytes(published)
    result = resolve_session(dest, choice=pick, expected_session=got["session_id"], bundle=target)
    assert result["status"] == "exported" and result["bundle"] == str(target)
    assert target.read_bytes() == published
    assert json.loads((dest / "resolved.json").read_text()) == result
