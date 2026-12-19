"""Approved cue delivery preserves byte identity and excludes raw inputs."""
import hashlib
import json
from zipfile import ZipFile

import numpy as np
import pytest
from scipy.io import wavfile

from sfx_forge.core import RequestRejected
from sfx_forge.event_workflow import run_events
from sfx_forge.game_export import export_approved


def _json(path, data):
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


@pytest.fixture
def bank(tmp_path):
    source, library = tmp_path / "source", tmp_path / "library"
    source.mkdir()
    library.mkdir()
    raw = source / "fixture.wav"
    t = np.arange(24000) / 8000
    wavfile.write(raw, 8000, (5000 * np.sin(2 * np.pi * (180*t + 60*t*t))).astype(np.int16))
    recipe = {"format": "recorded-foley-recipe-v1", "event": "gravel",
              "sources": {"fixture": {"title": "Test data", "author": "Fixture",
                          "url": "https://example.com/test", "license": "CC0-1.0",
                          "license_url": "https://creativecommons.org/publicdomain/zero/1.0/",
                          "kind": "recorded", "sha256": hashlib.sha256(raw.read_bytes()).hexdigest()}},
              "takes": [{"id": f"take-{i}", "layers": [{"source": "fixture", "first": first,
                          "end": first + 2000, "offset_ms": 0, "gain_db": 0}]}
                        for i, first in enumerate((0, 8000, 16000))]}
    _json(source / "manifest.json", recipe)
    _json(library / "manifest.json", {"format": "recorded-foley-request-library-v1",
          "sets": [{"id": "gravel", "action": "step", "material": "gravel", "gait": "walk",
                    "folder": "source", "default": True, "reason": "Test fixture"}]})
    cue = {"action": "step", "material": "gravel", "gait": "walk"}
    trace = _json(tmp_path / "trace.json", {"format": "sfx-studio-event-trace-v1",
                  "duration_ms": 1000, "events": [
                      {**cue, "cue": "dry", "at_ms": 50},
                      {**cue, "cue": "wet", "at_ms": 500, "space": "stone-corridor"},
                  ]})
    kwargs = {"root": tmp_path, "library": "library"}
    review = tmp_path / "review"
    run_events(trace, output=review, **kwargs)
    keep = tmp_path / "keep"
    run_events(trace, output=keep, approve=("dry", "wet"),
               reviewed=review / "review-receipt.json", **kwargs)
    return trace, keep / "approvals.json", review, source, recipe, kwargs


def test_exact_dry_and_baked_cues_export_without_trace(tmp_path, bank):
    _, approved, review, _, _, kwargs = bank
    first, second = tmp_path / "first.zip", tmp_path / "second.zip"
    mapping = export_approved(approved, cues=("wet", "dry"), bundle=first, **kwargs)
    assert export_approved(approved, bundle=second, **kwargs) == mapping
    assert first.read_bytes() == second.read_bytes()
    with ZipFile(first) as archive:
        assert json.loads(archive.read("cue-map.json")) == mapping
        assert "preview.wav" not in archive.namelist()
        assert not any(name.endswith("/fixture.wav") for name in archive.namelist())
        for cue in ("dry", "wet"):
            row = mapping["cues"][cue]
            assert row["delivery"] == ("baked" if cue == "wet" else "dry")
            for take in row["takes"]:
                file = take["file"]
                assert hashlib.sha256(archive.read(file)).hexdigest() == take["sha256"]
                assert archive.read(file) == (review / "takes" / cue / file.split("/")[-1]).read_bytes()
            for field in ("recipe", "manifest", "credits"):
                assert row[field] in archive.namelist()
        assert mapping["cues"]["wet"]["space_settings"] in archive.namelist()
    with pytest.raises(FileExistsError):
        export_approved(approved, bundle=first, **kwargs)


def test_legacy_decision_needs_trace_and_changed_audio_rejects(tmp_path, bank):
    trace, approved, _, source, recipe, kwargs = bank
    old = json.loads(approved.read_text())
    for item in old["cues"].values():
        item.pop("intent")
    legacy = _json(tmp_path / "legacy.json", old)
    bundle = tmp_path / "output.zip"
    with pytest.raises(RequestRejected, match="legacy approval needs a trace"):
        export_approved(legacy, bundle=bundle, **kwargs)
    assert not bundle.exists()
    assert "dry" in export_approved(legacy, trace=trace, cues=("dry",), bundle=bundle, **kwargs)["cues"]
    recipe["takes"][0]["layers"][0]["gain_db"] = -2
    _json(source / "manifest.json", recipe)
    changed = tmp_path / "changed.zip"
    with pytest.raises(RequestRejected, match="cannot reproduce approved cue"):
        export_approved(approved, bundle=changed, **kwargs)
    assert not changed.exists()
