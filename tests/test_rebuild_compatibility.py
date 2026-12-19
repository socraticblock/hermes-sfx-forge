"""Byte-exact restoration permits verified NumPy/SciPy version-label drift."""
import hashlib
import json
from zipfile import ZipFile

import numpy as np
import pytest
from scipy.io import wavfile

from sfx_forge.core import RequestRejected
from sfx_forge.foley import prepare_foley
from sfx_forge.studio_bundle import bundle_bytes, rebuild_bundle


@pytest.fixture
def archived_bundle(tmp_path):
    source = tmp_path / "recording"
    source.mkdir()
    wav = source / "fixture.wav"
    t = np.arange(8000) / 8000
    wavfile.write(wav, 8000, (5000 * np.sin(2 * np.pi * (180*t + 60*t*t))).astype(np.int16))
    (source / "manifest.json").write_text(json.dumps({
        "format": "recorded-foley-recipe-v1", "event": "fixture",
        "sources": {"fixture": {
            "title": "Test data", "author": "Fixture", "url": "https://example.com/test",
            "license": "CC0-1.0", "license_url": "https://creativecommons.org/publicdomain/zero/1.0/",
            "kind": "recorded", "sha256": hashlib.sha256(wav.read_bytes()).hexdigest(),
        }},
        "takes": [{"id": "take", "layers": [
            {"source": "fixture", "first": 0, "end": 4000, "offset_ms": 0, "gain_db": 0}
        ]}],
    }))
    recipe, manifest, audio = prepare_foley(source.name, root=tmp_path)
    old = {"numpy": "1.24.4", "scipy": "1.10.1"}
    # Stand-in for the observed case where another environment generated identical content.
    path = tmp_path / "archive.zip"
    path.write_bytes(bundle_bytes((recipe, {**manifest, **old}, audio),
                                  space="stone-corridor", bake=True))
    return path, source.name, manifest, old


def test_exact_content_restores_and_records_dependency_drift(tmp_path, archived_bundle):
    path, source, manifest, old = archived_bundle
    with pytest.raises(RequestRejected, match="versions differ"):
        rebuild_bundle(path, source, "strict", root=tmp_path, strict_toolchain=True)
    assert not (tmp_path / "strict").exists()

    result = rebuild_bundle(path, source, "restored", root=tmp_path)
    restored = tmp_path / "restored"
    assert json.loads((restored / "manifest.json").read_text()) == result
    assert result.pop("rebuild_toolchain") == {
        "archived": old, "current": {key: manifest[key] for key in old},
    }
    assert result == manifest
    with ZipFile(path) as archive:
        for name in ("take.wav", "space.json", "space-ir.wav", "baked/take.wav"):
            assert (restored / name).read_bytes() == archive.read(name)


@pytest.mark.parametrize("name", ["take.wav", "space-ir.wav", "CREDITS.txt", "baked/take.wav", "manifest.json"])
def test_dependency_drift_does_not_relax_integrity(tmp_path, archived_bundle, name):
    path, source, _, _ = archived_bundle
    tampered = tmp_path / "changed.zip"
    with ZipFile(path) as original, ZipFile(tampered, "w") as changed:
        for member in original.namelist():
            data = original.read(member)
            if member == "manifest.json" == name:
                data = data.replace(b'"passed": true', b'"passed": false')
            elif member == name:
                data = data[:-1] + bytes([data[-1] ^ 1])
            changed.writestr(member, data)
    with pytest.raises(RequestRejected, match="does not match"):
        rebuild_bundle(tampered, source, "not-written", root=tmp_path)
    assert not (tmp_path / "not-written").exists()
