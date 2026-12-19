"""Focused contract checks using a numerical fixture, not a claim of real Foley."""
import hashlib
import json

import numpy as np
import pytest
from scipy.io import wavfile

from sfx_forge.cli import main
from sfx_forge.core import RequestRejected
from sfx_forge.foley import render_foley


def fixture(root):
    source = root / "sources"
    source.mkdir()
    sr = 48000
    t = np.arange(2 * sr) / sr
    signal = 0.08 * np.sin(2 * np.pi * (135 * t + 100 * t**2))
    wavfile.write(source / "impact.wav", sr, (signal * 32768).astype(np.int16))
    meta = {"title": "Numerical test fixture", "author": "test fixture",
            "url": "https://example.com/source", "kind": "recorded", "license": "CC0-1.0",
            "license_url": "https://creativecommons.org/publicdomain/zero/1.0/",
            "sha256": hashlib.sha256((source / "impact.wav").read_bytes()).hexdigest()}
    layers = [{"source": "impact", "first": i, "end": i + 12000, "gain_db": -3,
               "offset_ms": 0} for i in (0, 15000, 30000)]
    doc = {"format": "recorded-foley-recipe-v1", "event": "example-step",
           "sources": {"impact": meta},
           "takes": [{"id": f"take-{i}", "layers": [layer]} for i, layer in enumerate(layers)]}
    put(source, doc)
    return source, doc


def put(source, doc):
    (source / "manifest.json").write_text(json.dumps(doc), encoding="utf-8")


def test_cli_renders_three_distinct_repeatable_takes(tmp_path, capsys):
    source, _ = fixture(tmp_path)
    original = (source / "impact.wav").read_bytes()
    args = ["foley", "--source-folder", "sources", "--root", str(tmp_path), "--json"]
    assert main(args + ["--folder", "first"]) == 0
    a = json.loads(capsys.readouterr().out)
    assert main(args + ["--folder", "second"]) == 0
    b = json.loads(capsys.readouterr().out)
    assert a == b
    assert a["passed"] and a["format"] == "recorded-foley-pack-v1"
    assert len({entry["sha256"] for entry in a["takes"]}) == 3
    for entry in a["takes"]:
        assert entry["qa"]["passed"]
        path = tmp_path / "first" / entry["file"]
        assert hashlib.sha256(path.read_bytes()).hexdigest() == entry["sha256"]
        rate, pcm = wavfile.read(path)
        assert rate == 44100 and pcm.dtype == np.int16 and pcm.ndim == 1
        assert pcm[0] == pcm[-1] == 0
    assert (source / "impact.wav").read_bytes() == original


@pytest.mark.parametrize("change,message", [
    (lambda d: d["sources"]["impact"].update(license="CC-BY-NC"), "recorded CC0"),
    (lambda d: d["sources"]["impact"].update(kind="generated"), "recorded CC0"),
    (lambda d: d["sources"]["impact"].update(sha256="0" * 64), "hash mismatch"),
    (lambda d: d["takes"][0]["layers"][0].update(end=200000), "end must be"),
    (lambda d: d["takes"][0]["layers"][0].update(gain_db=float("inf")), "gain_db"),
    (lambda d: d["takes"][1].update(layers=d["takes"][0]["layers"]), "duplicate rendered takes"),
])
def test_invalid_recipes_never_create_an_output_folder(tmp_path, change, message):
    source, doc = fixture(tmp_path)
    change(doc)
    put(source, doc)
    with pytest.raises(RequestRejected, match=message):
        render_foley("sources", "out", root=tmp_path)
    assert not (tmp_path / "out").exists()


def test_pack_refuses_overwrite(tmp_path):
    fixture(tmp_path)
    render_foley("sources", "out", root=tmp_path)
    path = tmp_path / "out" / "manifest.json"
    old = path.read_bytes()
    with pytest.raises(RequestRejected, match="overwrite"):
        render_foley("sources", "out", root=tmp_path)
    assert path.read_bytes() == old


def test_two_layers_keep_onsets_and_manifest(tmp_path):
    source, doc = fixture(tmp_path)
    take = doc["takes"][0]
    second = dict(take["layers"][0], first=15000, end=27000, gain_db=-20, offset_ms=35)
    take["layers"].append(second)
    put(source, doc)
    result = render_foley("sources", "out", root=tmp_path)
    first = result["takes"][0]
    assert first["layers"][1] == second
    assert first["qa"]["expected_samples"] == 11025 + round(35 * 44.1)


def test_readback_failure_never_writes_pass_manifest(tmp_path, monkeypatch):
    from sfx_forge import foley

    fixture(tmp_path)
    original = foley._read

    def wrong_written_bytes(fd, name, limit):
        raw = original(fd, name, limit)
        return raw + b"wrong" if name.startswith("take-") else raw

    monkeypatch.setattr(foley, "_read", wrong_written_bytes)
    with pytest.raises(RequestRejected, match="written bytes"):
        render_foley("sources", "out", root=tmp_path)
    assert not (tmp_path / "out" / "manifest.json").exists()


def test_existing_unrelated_files_prevent_publication(tmp_path):
    fixture(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    private = out / "notes.txt"
    private.write_text("leave this alone")
    with pytest.raises(RequestRejected, match="nonempty"):
        render_foley("sources", "out", root=tmp_path)
    assert list(out.glob("*.wav")) == []
    assert private.read_text() == "leave this alone"


def test_24_bit_mono_and_derivative_lineage(tmp_path):
    import wave

    source, doc = fixture(tmp_path)
    with wave.open(str(source / "impact.wav"), "wb") as dest:
        dest.setparams((1, 3, 48000, 0, "NONE", "not compressed"))
        t = np.arange(96000) / 48000
        pcm = (np.sin(2*np.pi*(120*t+90*t**2)) * (1 << 19)).astype(np.int32)
        little = pcm.astype("<i4").view(np.uint8).reshape(-1, 4)
        dest.writeframes(little[:, :3].tobytes())
    meta = doc["sources"]["impact"]
    meta.update(sha256=hashlib.sha256((source / "impact.wav").read_bytes()).hexdigest(),
                acquired_from="https://example.com/credited-split.wav", representation="derived")
    put(source, doc)
    result = render_foley("sources", "out", root=tmp_path)
    assert result["sources"]["impact"]["representation"] == "derived"
    assert all(entry["qa"]["passed"] for entry in result["takes"])
