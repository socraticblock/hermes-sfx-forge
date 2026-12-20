import hashlib
from http.client import HTTPConnection
import json
from io import BytesIO
from zipfile import ZipFile
from threading import Thread

import numpy as np
import pytest
from scipy.io import wavfile

from sfx_forge import studio_server
from sfx_forge.cli import main
from sfx_forge.core import RequestRejected
from sfx_forge.event_workflow import TRACE, run_events
from sfx_forge.studio_bundle import rebuild_bundle


@pytest.fixture
def desk(tmp_path):
    with studio_server._make_server(root=tmp_path, library="library") as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join()


def _http(desk, method, path, *, body=None, headers=None):
    with_close = HTTPConnection("127.0.0.1", desk.server_port, timeout=3)
    try:
        with_close.request(method, path, body=body, headers=headers or {})
        response = with_close.getresponse()
        return response.status, dict(response.getheaders()), response.read()
    finally:
        with_close.close()


def _post(desk, description="footsteps on gravel", render=False, **changed_headers):
    return _http(desk, "POST", "/api/request",
                 body=json.dumps({"description": description, "render": render}),
                 headers={"Origin": desk.origin, "X-Studio-Token": desk.token,
                          "Content-Type": "application/json", **changed_headers})


def _recordings(root):
    library, source = root / "library", root / "source"
    library.mkdir()
    source.mkdir()
    wav = source / "test.wav"
    t = np.arange(48000) / 48000
    wavfile.write(wav, 48000, (2000 * np.sin(2 * np.pi * (180*t + 60*t*t))).astype(np.int16))
    metadata = {"title": "Test data", "author": "Fixture",
                "url": "https://example.com/test", "license": "CC0-1.0",
                "license_url": "https://creativecommons.org/publicdomain/zero/1.0/",
                "kind": "recorded", "sha256": hashlib.sha256(wav.read_bytes()).hexdigest()}
    recipe = {
        "format": "recorded-foley-recipe-v1", "event": "gravel-walk", "sources": {"test": metadata},
        "takes": [{"id": f"take-{i}", "layers": [
            {"source": "test", "first": start, "end": start + 9000, "offset_ms": 0, "gain_db": 0}
        ]} for i, start in enumerate((0, 12000, 24000))],
    }
    manifest = {
        "format": "recorded-foley-request-library-v1",
        "sets": [{"id": "gravel-walk", "action": "step", "material": "gravel", "gait": "walk",
                  "folder": "source", "default": True, "reason": "Test fixture, not sample assets."}],
    }
    (library / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (source / "manifest.json").write_text(json.dumps(recipe), encoding="utf-8")


def test_ready_page_and_host_boundary(desk):
    assert desk.server_address[0] == "127.0.0.1"
    code, headers, body = _http(desk, "GET", "/")
    assert code == 200 and desk.token.encode() in body
    assert "__STUDIO_TOKEN__" not in body.decode()
    assert headers["Cache-Control"] == "no-store"
    assert headers["Cross-Origin-Resource-Policy"] == "same-origin"
    assert "Access-Control-Allow-Origin" not in headers
    assert _http(desk, "GET", "/", headers={"Host": "example.test"})[0] == 403
    assert _http(desk, "GET", "/library/manifest.json")[0] == 404
    assert _http(desk, "GET", "/audio/" + "0" * 32 + "/unused.wav")[0] == 404


@pytest.mark.parametrize("header,value", [("Origin", "http://example.test"), ("Origin", "null"),
                                           ("X-Studio-Token", "0" * 64),
                                           ("Host", "localhost")])
def test_post_requires_exact_credentials(desk, header, value, monkeypatch):
    monkeypatch.setattr(studio_server, "handle_request", lambda *_a, **_k: pytest.fail("called"))
    assert _post(desk, render=True, **{header: value})[0] == 403


@pytest.mark.parametrize("body,expected", [
    (b"x" * 4097, 413),
    (b"\xff", 400),
    (b'{"description":"steps","render":0}', 400),
    (b'{"description":"steps","render":true,"folder":"override"}', 400),
    (b'{"description":"steps","render":false,"render":true}', 400),
])
def test_body_is_bounded_and_strict(desk, body, expected, monkeypatch):
    monkeypatch.setattr(studio_server, "handle_request", lambda *_a, **_k: pytest.fail("called"))
    headers = {"Origin": desk.origin, "X-Studio-Token": desk.token, "Content-Type": "application/json"}
    assert _http(desk, "POST", "/api/request", body=body, headers=headers)[0] == expected


def test_plan_no_match_and_render_only_id_scoped_audio(desk):
    _recordings(desk.root)
    code, _, body = _post(desk)
    assert code == 200 and json.loads(body)["status"] == "planned"
    code, _, body = _post(desk, "running on gravel", True)
    assert code == 200 and json.loads(body)["status"] == "no-match"
    assert not list(desk.root.glob("studio-*"))

    code, _, body = _post(desk, render=True)
    result = json.loads(body)
    assert code == 200 and result["status"] == "rendered"
    takes = result["manifest"]["takes"]
    assert len(takes) == 3
    assert not list(desk.root.glob("studio-*"))
    code, headers, bundle = _http(desk, "GET", result["bundle_url"])
    assert code == 200 and headers["Content-Disposition"] == 'attachment; filename="gravel-walk.zip"'
    assert headers["Content-Type"] == "application/zip"
    with ZipFile(BytesIO(bundle)) as archive:
        assert set(archive.namelist()) == {"recipe.json", "manifest.json", "CREDITS.txt",
                                          *(take["file"] for take in takes)}
        assert b"Fixture" in archive.read("CREDITS.txt")
        assert archive.read("recipe.json") == (desk.root / "source/manifest.json").read_bytes()
        expected = json.loads(archive.read("manifest.json"))
        assert all("preview_url" not in take for take in expected["takes"])
    path = desk.root / "kept.zip"
    path.write_bytes(bundle)
    tampered = desk.root / "tampered.zip"
    with ZipFile(path) as original, ZipFile(tampered, "w") as modified:
        for name in original.namelist():
            content = original.read(name)
            modified.writestr(name, (bytes([content[0] ^ 1]) + content[1:])
                              if name == takes[0]["file"] else content)
    from sfx_forge.core import RequestRejected
    with pytest.raises(RequestRejected, match="saved file does not match"):
        rebuild_bundle(tampered, "source", "tampered", root=desk.root)
    assert not (desk.root / "tampered").exists()
    # The external source recipe is not needed when rebuilding the kept one.
    (desk.root / "source/manifest.json").unlink()
    assert rebuild_bundle(path, "source", "rebuilt", root=desk.root) == expected
    for take in takes:
        assert hashlib.sha256((desk.root / "rebuilt" / take["file"]).read_bytes()).hexdigest() == take["sha256"]
    for take in takes:
        url = take["preview_url"]
        code, headers, audio = _http(desk, "GET", url)
        assert code == 200 and audio[:4] == b"RIFF"
        assert headers["Content-Type"] == "audio/wav"
        assert hashlib.sha256(audio).hexdigest() == take["sha256"]
        code, headers, partial = _http(desk, "GET", url, headers={"Range": "bytes=0-3"})
        assert code == 206 and partial == b"RIFF"
        assert headers["Content-Range"] == f"bytes 0-3/{len(audio)}"
        assert _http(desk, "GET", url, headers={"Range": "bytes=999999-1000000"})[0] == 416
        assert _http(desk, "GET", url.rsplit("/", 1)[0] + "/test.wav")[0] == 404


def test_hashed_preview_retention_is_bounded(desk, monkeypatch):
    _recordings(desk.root)
    monkeypatch.setattr(studio_server, "_MAX_PREVIEW_PACKS", 1)
    _, _, body = _post(desk, render=True)
    first_result = json.loads(body)
    first = first_result["manifest"]["takes"][0]["preview_url"]
    _, _, body = _post(desk, render=True)
    second = json.loads(body)["manifest"]["takes"][0]["preview_url"]
    assert first != second and _http(desk, "GET", first)[0] == 404
    assert _http(desk, "GET", second)[0] == 200
    assert _http(desk, "GET", first_result["bundle_url"])[0] == 404
    assert not list(desk.root.glob("studio-*"))


def test_preview_reads_require_verified_local_wav(desk, monkeypatch):
    _recordings(desk.root)
    original = studio_server.handle_request

    def workflow(*args, **kwargs):
        result = original(*args, **kwargs)
        result["_prepared"][2][result["manifest"]["takes"][0]["file"]] = b"not the verified wav"
        return result

    monkeypatch.setattr(studio_server, "handle_request", workflow)
    assert _post(desk, render=True)[0] == 500
    assert not desk.previews


def test_cli_keep_rebuild_no_overwrite_or_substitution(desk, capsys):
    from sfx_forge.cli import main
    _recordings(desk.root)
    path = desk.root / "kept.zip"
    args = ["studio", "footsteps on gravel", "--library", "library",
            "--root", str(desk.root), "--bundle", str(path), "--json"]
    assert main(args) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["bundle"] == str(path) and "_prepared" not in result
    audio = path.read_bytes()
    assert main(args) == 1
    assert path.read_bytes() == audio
    capsys.readouterr()
    no_match = desk.root / "no-match.zip"
    assert main(["studio", "running footsteps on gravel", "--library", "library",
                 "--root", str(desk.root), "--bundle", str(no_match)]) == 3
    assert not no_match.exists()
    assert main(["studio-rebuild", str(path), "--source-folder", "source", "--folder",
                 "restored", "--root", str(desk.root)]) == 0
    (desk.root / "source/test.wav").write_bytes(b"wrong recording")
    assert main(["studio-rebuild", str(path), "--source-folder", "source", "--folder",
                 "wrong", "--root", str(desk.root)]) == 2
    assert not (desk.root / "wrong").exists()


def test_space_preview_and_keep_are_separate_from_dry(desk):
    _recordings(desk.root)
    result = json.loads(_post(desk, render=True)[2])
    link = result["bundle_url"]
    dry = _http(desk, "GET", link)[2]
    for space in ("stone-corridor", "vaulted-chamber"):
        code, _, impulse = _http(desk, "GET", f"/space/{space}.wav")
        assert code == 200 and impulse.startswith(b"RIFF")
        code, headers, wet = _http(desk, "GET", link[:-4] + f"/{space}.zip")
        assert code == 200 and space in headers["Content-Disposition"]
        with ZipFile(BytesIO(wet)) as treatment, ZipFile(BytesIO(dry)) as original:
            assert set(treatment.namelist()) - set(original.namelist()) == {"space.json", "space-ir.wav"}
            assert all(treatment.read(name) == original.read(name) for name in original.namelist())
            assert treatment.read("space-ir.wav") == impulse
            metadata = json.loads(treatment.read("space.json"))
            assert metadata["id"] == space and metadata["mode"] == "separate"
            assert metadata["wet_gain"] == 1
            assert metadata["ir_sha256"] == hashlib.sha256(impulse).hexdigest()
    assert _http(desk, "GET", "/space/other.wav")[0] == 404
    assert _http(desk, "GET", link[:-4] + "/other.zip")[0] == 404
    assert not list(desk.root.glob("studio-*"))


def test_spaces_are_agent_discoverable_and_baked_bundle_rebuilds(desk, capsys):
    from sfx_forge.cli import main
    _recordings(desk.root)
    head = str(desk.root)
    assert main(["studio-spaces", "--json"]) == 0
    options = json.loads(capsys.readouterr().out)
    assert [x["id"] for x in options["spaces"]] == ["dry", "stone-corridor", "vaulted-chamber"]
    path = desk.root / "baked.zip"
    command = ["studio", "footsteps on gravel", "--library", "library", "--root", head]
    assert main(command + ["--space", "vaulted-chamber", "--bake-space", "--bundle", str(path), "--json"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["space"] == {"id": "vaulted-chamber", "mode": "baked"}
    with ZipFile(path) as z:
        room = json.loads(z.read("space.json"))
        _, ir = wavfile.read(BytesIO(z.read("space-ir.wav")))
        assert len(ir) > 60000 and not np.any(ir[:1000])
        for take in result["manifest"]["takes"]:
            name = take["file"]
            raw, wet = z.read(name), z.read("baked/" + name)
            assert hashlib.sha256(raw).hexdigest() == take["sha256"]
            assert hashlib.sha256(wet).hexdigest() == room["baked_takes"]["baked/" + name]
            _, x = wavfile.read(BytesIO(raw))
            _, y = wavfile.read(BytesIO(wet))
            assert len(y) > len(x)
            assert int(np.max(np.abs(y))) < 26216
            assert np.max(np.abs(x[:1000].astype(int) - y[:1000].astype(int))) <= 1
    assert main(["studio-rebuild", str(path), "--source-folder", "source",
                 "--folder", "rebuilt-room", "--root", head]) == 0
    with ZipFile(path) as z:
        for name in z.namelist():
            if name not in ("recipe.json", "CREDITS.txt"):
                assert (desk.root / "rebuilt-room" / name).read_bytes() == z.read(name)
    assert main(command + ["--bake-space"]) == 2
    assert main(command + ["--space", "stone-corridor"]) == 2


def test_baked_room_handles_a_source_shorter_than_its_first_reflection():
    from sfx_forge.studio_space import baked_takes, room_impulse, RATE
    length = round(.020 * RATE)
    raw = BytesIO()
    wavfile.write(raw, RATE, np.full(length, 2000, dtype=np.int16))
    baked, gain = baked_takes({"short.wav": raw.getvalue()}, room_impulse("vaulted-chamber"))
    _, y = wavfile.read(BytesIO(baked["short.wav"]))
    assert gain == 1 and np.all(y[:length] == 2000)
    assert not np.any(y[length:round(.026 * RATE)])
    assert np.any(y[round(.026 * RATE):])


# Engine-neutral event audition and approval integration.
def _put(path, payload):
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _trace(base, steps=9):
    events = [{"at_ms": 100 + i * 350, "cue": "floor-walk", "action": "step",
               "material": "gravel", "gait": "walk"} for i in range(steps)]
    events += [{"at_ms": 3800, "cue": "land", "action": "landing", "material": "stone", "priority": "important"},
               {"at_ms": 3900, "cue": "silent-focus", "action": "focus", "silent": True}]
    return _put(base / "events.json", {"format": TRACE, "duration_ms": 4200, "events": events})


def test_cli_audition_then_approval_and_repeat(tmp_path, capsys):
    _recordings(tmp_path)
    trace = _trace(tmp_path)
    r1, r2, r3 = (tmp_path / x for x in ("initial", "kept", "next"))
    cmd = ["studio-events", str(trace), "--root", str(tmp_path), "--library", "library", "--json"]
    assert main(cmd + ["--out", str(r1)]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["coverage"] == {
        "auditionable_events": 9, "important_gap_events": 1, "gap_events": 1,
        "intentional_silence_events": 1,
        "take_reuse": [{"cue": "floor-walk", "event_count": 9, "distinct_takes": 3}],
    }
    assert [e["take"] for e in report["playback"]["assignments"]] == ["take-0.wav", "take-1.wav", "take-2.wav"] * 3
    assert json.loads((r1 / "approvals.json").read_text())["cues"] == {}
    assert "preview.wav" in (r1 / "review.html").read_text()
    assert main(cmd + ["--out", str(r2), "--approve", "floor-walk", "--reviewed", str(r1 / "report.json")]) == 0
    capsys.readouterr()
    assert main(cmd + ["--out", str(r3), "--approvals", str(r2 / "approvals.json")]) == 0
    stable = json.loads(capsys.readouterr().out)
    assert {e["cue"] for e in stable["changes"]} == {"land"}
    assert (r1 / "preview.wav").read_bytes() == (r2 / "preview.wav").read_bytes() == (r3 / "preview.wav").read_bytes()
    assert (r2 / "approvals.json").read_bytes() == (r3 / "approvals.json").read_bytes()


def test_changed_catalog_cannot_silently_update_decision(tmp_path):
    _recordings(tmp_path)
    trace = _trace(tmp_path, steps=1)
    review, kept = tmp_path / "reviewed", tmp_path / "kept"
    cfg = {"library": "library", "root": tmp_path}
    run_events(trace, **cfg, output=review)
    run_events(trace, **cfg, output=kept, approve=["floor-walk"], reviewed=review / "report.json")
    old = kept / "approvals.json"
    source = tmp_path / "source/manifest.json"
    recipe = json.loads(source.read_text())
    recipe["takes"][0]["layers"][0]["gain_db"] = -1
    _put(source, recipe)
    current = run_events(trace, **cfg, approvals=old)
    floor = next(row for row in current["changes"] if row["cue"] == "floor-walk")
    assert floor["change"] == "changed" and floor["status"] == "candidate"
    out = tmp_path / "stale"
    with pytest.raises(RequestRejected, match="cue changed since"):
        run_events(trace, **cfg, approvals=old, output=out, approve=["floor-walk"], reviewed=review / "report.json")
    assert not out.exists()
    rereview = tmp_path / "needs-review"
    run_events(trace, **cfg, approvals=old, output=rereview)
    assert old.read_bytes() == (rereview / "approvals.json").read_bytes()


def test_pinned_approved_set_survives_new_default(tmp_path):
    _recordings(tmp_path)
    trace = _trace(tmp_path, steps=1)
    review, kept = tmp_path / "reviewed", tmp_path / "kept"
    cfg = {"library": "library", "root": tmp_path}
    run_events(trace, **cfg, output=review)
    run_events(trace, **cfg, output=kept, approve=["floor-walk"], reviewed=review / "report.json")
    lib = tmp_path / "library/manifest.json"
    index = json.loads(lib.read_text())
    row = index["sets"][0]
    extra = {**row, "id": "new-default", "folder": "not-installed"}
    row["default"] = False
    index["sets"].append(extra)
    _put(lib, index)
    current = run_events(trace, **cfg, approvals=kept / "approvals.json")
    assert next(e for e in current["cues"] if e["cue"] == "floor-walk")["status"] == "approved"


def test_unknown_surface_and_bad_events_do_not_guess(tmp_path):
    _recordings(tmp_path)
    cfg = {"library": "library", "root": tmp_path}
    trace = _put(tmp_path / "unknown.json", {"format": TRACE, "duration_ms": 1500,
                   "events": [{"cue": "walk", "action": "step", "at_ms": 30}]})
    r = run_events(trace, **cfg, output=tmp_path / "silent")
    assert r["cues"][0]["status"] == "unknown-material"
    assert r["playback"]["assignments"] == []
    doc = json.loads(trace.read_text())
    doc["events"].append({"cue": "walk", "action": "step", "at_ms": 100, "material": "stone"})
    _put(trace, doc)
    with pytest.raises(RequestRejected, match="conflicting"):
        run_events(trace, **cfg)


def test_first_run_missing_source_is_actionable_for_human_and_agent(desk, capsys):
    _recordings(desk.root)
    (desk.root / "source/test.wav").unlink()
    result = json.loads(_post(desk)[2])
    assert result["availability"] == "not-checked"
    result = json.loads(_post(desk, render=True)[2])
    assert (result["status"], result["availability"], result["missing_source"]) == (
        "unavailable", "missing-source", "test.wav")
    assert str(desk.root) not in result["reason"]
    assert "test.wav" in result["reason"] and "bundle_url" not in result
    assert main(["studio", "--action", "step", "--material", "gravel", "--gait", "walk",
                 "--library", "library", "--root", str(desk.root),
                 "--bundle", str(desk.root / "unavailable.zip"), "--json"]) == 2
    assert json.loads(capsys.readouterr().out)["missing_source"] == "test.wav"


def test_agent_catalog_and_request_suggestion(desk, capsys):
    _recordings(desk.root)
    args = ["--library", "library", "--root", str(desk.root), "--json"]
    assert main(["studio-catalog", *args]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["sets"][0]["material"] == "gravel" and result["sets"][0]["availability"] == "sources-present"
    assert main(["studio", "--action", "step", "--material", "gravel", "--gait", "walk", *args]) == 0
    exact = json.loads(capsys.readouterr().out)
    assert exact["selected"]["id"] == "gravel-walk"
    assert main(["studio", "boots crunching on loose gravel", *args]) == 3
    flexible = json.loads(capsys.readouterr().out)
    assert flexible["intent"]["suggested_request"]["drops_unverified_details"]
    assert flexible["selected"] is None


def test_approval_receipt_handles_large_review_and_all_takes(tmp_path):
    _recordings(tmp_path)
    catalog = tmp_path / "library/manifest.json"
    original = json.loads(catalog.read_text())
    original["sets"][0]["reason"] = "ქართველი " * 20
    _put(catalog, original)
    events = [{"at_ms": i * 100, "cue": f"walk-{i % 16:02d}", "action": "step",
               "material": "gravel", "gait": "walk"} for i in range(128)]
    events[-1].update(cue="walk-00")
    trace = _put(tmp_path / "big.json", {"format": TRACE, "duration_ms": 14000, "events": events})
    options = {"root": tmp_path, "library": "library"}
    review, kept = tmp_path / "review", tmp_path / "kept"
    report = run_events(trace, **options, output=review)
    assert len(report["cues"]) == 16 and len(report["playback"]["assignments"]) == 128
    assert (review / "review-receipt.json").stat().st_size < 10000
    assert (review / "takes/walk-00/take-0.wav").exists()
    follow = run_events(trace, **options, output=kept, approve=["walk-00"], reviewed=review / "review-receipt.json")
    approved = next(x for x in follow["cues"] if x["cue"] == "walk-00")
    assert approved["status"] == "approved" and approved["change"] == "explicitly-approved"
    assert "does not approve the overall mix" in approved["reason"]
    assert "Listen at 0:00.000" in (review / "review.html").read_text()


def test_review_keeps_gap_times_and_notes_ambience_provenance(tmp_path):
    _recordings(tmp_path)
    trace = _trace(tmp_path, steps=1)
    bed = tmp_path / "context.wav"
    wavfile.write(bed, 44100, np.zeros(44100, dtype=np.int16))
    review = tmp_path / "bed-audition"
    report = run_events(trace, root=tmp_path, library="library", ambience=bed, ambience_credit="Local test bed",
                        output=review)
    gap = next(x for x in report["changes"] if x["cue"] == "land")
    assert gap["events"] == [{"at_ms": 3800, "priority": "important"}]
    candidate = next(x for x in report["cues"] if x["cue"] == "floor-walk")
    assert len(candidate["auditioned_takes"]) == 1 and len(candidate["bank_files"]) == 3
    assert report["playback"]["ambience"] == {"sha256": hashlib.sha256(bed.read_bytes()).hexdigest(),
                                              "credit": "Local test bed", "license_verified": False}
    html = (review / "review.html").read_text()
    assert "Listen at 0:03.800" in html and "Hear all 3 takes (1 fully present in timeline)" in html
    assert "Context bed: Local test bed" in html


def test_event_review_compares_aligned_tracks_and_keeps_candidate_receipt(tmp_path):
    _recordings(tmp_path)
    trace = _trace(tmp_path, steps=1)
    reference, bed = tmp_path / "cue-track.wav", tmp_path / "bed.wav"
    rate = 44100
    x = np.zeros(round(4.2 * rate), dtype=np.int16)
    x[4410:8000] = 2000
    wavfile.write(reference, rate, x)
    wavfile.write(bed, rate, np.full(len(x), 80, dtype=np.int16))
    review = tmp_path / "paired"
    report = run_events(trace, root=tmp_path, library="library", reference=reference,
                        reference_credit="Existing cue recording", ambience=bed,
                        ambience_credit="Local ambience", ambience_gain_db=0., output=review)
    playback = report["playback"]
    assert playback["reference"]["same_context_bed"] and playback["stats"]["ambience_gain_db"] == 0
    recorded = (review / "reference.wav").read_bytes()
    assert playback["reference"]["preview_sha256"] == hashlib.sha256(recorded).hexdigest()
    assert playback["sha256"] == hashlib.sha256((review / "preview.wav").read_bytes()).hexdigest()
    assert playback["reference"]["preview_sha256"] != playback["sha256"]
    html = (review / "review.html").read_text()
    assert 'Version 1' in html and 'Version 2' in html and 'Existing cue recording' not in html
    receipt = json.loads((review / "review-receipt.json").read_text())
    assert receipt["preview_sha256"] == playback["sha256"]


def test_paired_choice_is_reused_but_never_approves_and_expires_on_change(tmp_path):
    _recordings(tmp_path)
    trace = _trace(tmp_path, steps=1)
    rate = 44100
    x = np.zeros(round(4.2 * rate), dtype=np.int16)
    x[4500:6000] = 1900
    reference = tmp_path / "reference-track.wav"
    wavfile.write(reference, rate, x)
    base = dict(root=tmp_path, library="library", reference=reference,
                review_note="Hear the release at the pull, not a wall impact.")
    first, next_run = tmp_path / "first-pair", tmp_path / "same-pair"
    run = run_events(trace, **base, output=first)
    comparison = run["playback"]["comparison"]
    assert sorted(comparison["order"]) == ["candidate", "reference"]
    assert comparison["decision_status"] == "unrecorded"
    file = _put(tmp_path / "choice.json", {"format": "sfx-studio-comparison-choice-v1",
                "pair_sha256": comparison["pair_sha256"], "choice": "keep-current",
                "reason": "Clearer at the trigger."})
    again = run_events(trace, **base, decision=file, output=next_run)
    assert again["playback"]["comparison"]["decision"]["choice"] == "keep-current"
    assert again["playback"]["comparison"]["decision_status"] == "current"
    assert json.loads((next_run / "approvals.json").read_text())["cues"] == {}
    with pytest.raises(RequestRejected, match="does not support approving"):
        run_events(trace, **base, decision=file, output=tmp_path / "no-install",
                   approve=["floor-walk"], reviewed=first / "review-receipt.json")
    assert not (tmp_path / "no-install").exists()
    x[4500:6000] //= 2
    wavfile.write(reference, rate, x)
    stale = run_events(trace, **base, decision=file, output=tmp_path / "changed-pair")
    assert stale["playback"]["comparison"]["decision_status"] == "stale"
    assert stale["playback"]["comparison"]["decision"] is None


@pytest.mark.parametrize("which", ["preview", "reference"])
@pytest.mark.parametrize("receipt", ["review-receipt.json", "report.json"])
def test_browser_approval_rejects_changed_audition_audio(tmp_path, which, receipt):
    _recordings(tmp_path)
    trace = _trace(tmp_path)
    rate = 44100
    ref = tmp_path / "existing.wav"
    x = np.zeros(round(4.2 * rate), dtype=np.int16)
    x[4500:6000] = 1900
    wavfile.write(ref, rate, x)
    opts = dict(root=tmp_path, library="library", reference=ref)
    review = tmp_path / "pair"
    report = run_events(trace, **opts, output=review)
    comparison = report["playback"]["comparison"]
    choice = _put(tmp_path / "pick.json", {
        "format": "sfx-studio-comparison-choice-v1", "pair_sha256": comparison["pair_sha256"],
        "choice": "prefer-candidate"})
    changed = review / f"{which}.wav"
    changed.write_bytes(changed.read_bytes() + b"\0")
    dest = tmp_path / f"out-{which}-{receipt}"
    with pytest.raises(RequestRejected, match=f"{which} audio changed"):
        run_events(trace, **opts, decision=choice, approve=["floor-walk"],
                   reviewed=review / receipt, output=dest)
    assert not dest.exists()


@pytest.mark.parametrize("which", ["candidate", "reference"])
def test_browser_approval_rejects_changed_presentation_copy(tmp_path, which):
    _recordings(tmp_path)
    trace = _trace(tmp_path)
    rate = 44100
    ref = tmp_path / "existing.wav"
    x = np.zeros(round(4.2 * rate), dtype=np.int16)
    x[4500:6000] = 1900
    wavfile.write(ref, rate, x)
    opts = dict(root=tmp_path, library="library", reference=ref)
    review = tmp_path / "pair"
    report = run_events(trace, **opts, output=review)
    comparison = report["playback"]["comparison"]
    order = comparison["order"]
    choice = _put(tmp_path / "pick.json", {
        "format": "sfx-studio-comparison-choice-v1", "pair_sha256": comparison["pair_sha256"],
        "choice": "prefer-candidate"})
    swapped = order.index("reference" if which == "candidate" else "candidate") + 1
    changed = review / f"version-{order.index(which) + 1}.wav"
    changed.write_bytes((review / f"version-{swapped}.wav").read_bytes())
    dest = tmp_path / f"out-{which}"
    with pytest.raises(RequestRejected, match=f"version-{order.index(which) + 1}.wav audio changed"):
        run_events(trace, **opts, decision=choice, approve=["floor-walk"],
                   reviewed=review / "review-receipt.json", output=dest)
    assert not dest.exists()


def test_browser_approval_binds_receipt_to_regenerated_preview(tmp_path):
    _recordings(tmp_path)
    trace = _trace(tmp_path)
    rate = 44100
    ref = tmp_path / "existing.wav"
    x = np.zeros(round(4.2 * rate), dtype=np.int16)
    x[4500:6000] = 1900
    wavfile.write(ref, rate, x)
    opts = dict(root=tmp_path, library="library", reference=ref)
    review = tmp_path / "pair"
    report = run_events(trace, **opts, output=review)
    comparison = report["playback"]["comparison"]
    choice = _put(tmp_path / "pick.json", {
        "format": "sfx-studio-comparison-choice-v1", "pair_sha256": comparison["pair_sha256"],
        "choice": "prefer-candidate"})
    altered = review / "preview.wav"
    altered.write_bytes(altered.read_bytes() + b"\0")
    receipt_path = review / "review-receipt.json"
    receipt = json.loads(receipt_path.read_text())
    receipt["preview_sha256"] = hashlib.sha256(altered.read_bytes()).hexdigest()
    receipt_path.write_text(json.dumps(receipt))
    dest = tmp_path / "out"
    with pytest.raises(RequestRejected, match="does not match the regenerated comparison"):
        run_events(trace, **opts, decision=choice, approve=["floor-walk"],
                   reviewed=receipt_path, output=dest)
    assert not dest.exists()


def test_blind_page_uses_neutral_version_copies_and_hides_answer_files(tmp_path):
    _recordings(tmp_path)
    trace = _trace(tmp_path)
    ref = tmp_path / "existing.wav"
    rate = 44100
    x = np.zeros(round(4.2 * rate), dtype=np.int16)
    x[4500:6000] = 1900
    wavfile.write(ref, rate, x)
    review = tmp_path / "pair"
    report = run_events(trace, root=tmp_path, library="library", reference=ref, output=review)
    order = report["playback"]["comparison"]["order"]
    html = (review / "review.html").read_text()
    for leaked in ("reference.wav", "preview.wav", "report.json", "review-receipt.json", "approvals.json"):
        assert leaked not in html
    assert 'data-track="version-1.wav"' in html and 'data-track="version-2.wav"' in html
    assert '<p id="blind-result" role="status"></p>' in html
    roles = {"reference": (review / "reference.wav").read_bytes(),
             "candidate": (review / "preview.wav").read_bytes()}
    for i, role in enumerate(order, 1):
        assert (review / f"version-{i}.wav").read_bytes() == roles[role]


def test_latch_one_shot_plays_only_at_release_and_wall_stays_silent(tmp_path, capsys):
    _recordings(tmp_path)
    catalog = tmp_path / "library/manifest.json"
    doc = json.loads(catalog.read_text())
    doc["sets"][0].update(id="latch-metal", action="latch", material="metal", gait=None)
    _put(catalog, doc)
    source = tmp_path / "source/manifest.json"
    receipt = json.loads(source.read_text())
    receipt["event"] = "latch-metal"
    receipt["takes"] = receipt["takes"][:1]
    _put(source, receipt)
    args = ["--library", "library", "--root", str(tmp_path), "--json"]
    assert main(["studio", "--action", "latch", "--material", "metal", *args]) == 0
    assert json.loads(capsys.readouterr().out)["selected"]["gait"] is None
    trace = _put(tmp_path / "lever.json", {"format": TRACE, "duration_ms": 3000, "events": [
        {"at_ms": 650, "cue": "pull-release", "action": "latch", "material": "metal", "priority": "important"},
        {"at_ms": 1570, "cue": "slab-passable", "action": "wall", "silent": True}]})
    r = run_events(trace, library="library", root=tmp_path, output=tmp_path / "one-shot")
    assert [(x["at_ms"], x["cue"]) for x in r["playback"]["assignments"]] == [(650, "pull-release")]
    assert r["coverage"]["intentional_silence_events"] == 1
    assert len(next(x for x in r["cues"] if x["cue"] == "pull-release")["bank_files"]) == 1


def test_browser_catalog_reports_local_presence_and_unsupported_requests(desk):
    _recordings(desk.root)
    assert _http(desk, "GET", "/api/catalog")[0] == 403
    headers = {"X-Studio-Token": desk.token}
    status, _, payload = _http(desk, "GET", "/api/catalog", headers=headers)
    assert status == 200 and json.loads(payload)["sets"][0]["availability"] == "sources-present"
    (desk.root / "source/test.wav").unlink()
    status, _, payload = _http(desk, "GET", "/api/catalog", headers=headers)
    assert status == 200 and json.loads(payload)["sets"][0]["availability"] == "missing-files"
    status, _, payload = _post(desk, "basic staff cast", True)
    result = json.loads(payload)
    assert status == 200 and result["status"] == "unsupported" and "bundle_url" not in result


def test_dry_source_shortlist_matches_verified_upstream_files(desk, tmp_path):
    from pathlib import Path

    source_index = json.loads((Path(__file__).resolve().parents[1] / "sound-sources.json").read_text())
    upstream = next(s for s in source_index["sources"] if s["id"] == "kenney-interface")
    expected = upstream["member_index"]["byte_verified_examples"]
    library = next(s for s in source_index["sources"] if s["id"] == "bigsoundbank")
    doors = {r["preview_file"]: r for r in library["example_assets"] if "preview_file" in r}
    api = "/api/source-shortlist"
    assert _http(desk, "GET", api)[0] == 403
    status, _, body = _http(desk, "GET", api, headers={"X-Studio-Token": desk.token})
    assert status == 200
    items = json.loads(body)["items"]
    assert [item["id"] for item in items] == ["click-001", "click-002", "click-003", "door-open", "door-close"]
    for item in items:
        file_name = item["id"].replace("-", "_") + ".wav"
        record = doors[file_name] if file_name in doors else expected[file_name]
        assert item["seconds"] == record["seconds"]
        assert (item["creator"], item["license"], item["source_url"]) == (
            record.get("creator", "Kenney"), "CC0-1.0", record.get("source_url", upstream["browse_url"]))
        url = item["audio_url"]
        status, headers, wav = _http(desk, "GET", url)
        assert status == 200 and headers["Content-Type"] == "audio/wav"
        assert hashlib.sha256(wav).hexdigest() == record["sha256"]
        partial, _, first = _http(desk, "GET", url, headers={"Range": "bytes=0-11"})
        assert partial == 206 and first == wav[:12]
        assert _http(desk, "HEAD", url)[2] == b""
    assert not any(tmp_path.iterdir())


def test_dry_source_shortlist_skips_nonmatching_resource(desk, tmp_path, monkeypatch):
    damaged = tmp_path / "source_previews"
    damaged.mkdir()
    (damaged / "click_001.wav").write_bytes(b"incorrect sample")
    monkeypatch.setattr(studio_server, "files", lambda package: tmp_path)
    status, _, body = _http(desk, "GET", "/api/source-shortlist",
                            headers={"X-Studio-Token": desk.token})
    assert status == 200 and json.loads(body) == {"items": []}
    for url in ("/source-previews/click-001.wav", "/source-previews/click-999.wav",
                "/source-previews/door-open.wav"):
        assert _http(desk, "GET", url)[0] == 404
