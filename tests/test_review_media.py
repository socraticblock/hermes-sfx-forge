import hashlib
import json
import wave

import pytest

from sfx_forge.review_media import create_phone_preview


def wav(path, pcm, *, rate=44100, channels=1, width=2):
    with wave.open(str(path), "wb") as w:
        w.setparams((channels, width, rate, 0, "NONE", "not compressed"))
        w.writeframes(pcm)


@pytest.mark.parametrize("reverse", [False, True])
def test_blind_exact_sequence(tmp_path, reverse):
    tracks = [b'\x01\x00' * 441, b'\xf3\xff' * 441]
    order = ["reference", "candidate"]
    for filename, pcm in zip(("reference.wav", "preview.wav"), tracks):
        wav(tmp_path / filename, pcm)
    out = tmp_path / "listen.wav"
    if reverse:
        order.reverse()
        tracks.reverse()
    meta = create_phone_preview(tmp_path, order, out)
    assert not any(role in json.dumps(meta) for role in order)
    assert meta["sha256"] == hashlib.sha256(out.read_bytes()).hexdigest()
    with wave.open(str(out), "rb") as w:
        assert w.getparams()[:3] == (1, 2, 44100)
        v1, v2 = meta["versions"]
        assert v1 == dict(version=1, start_frame=0, end_frame=441, start_seconds=0, end_seconds=.01)
        assert v2["version"] == 2 and v2["start_seconds"] == .81
        assert v2["end_seconds"] == meta["duration_seconds"] == .82
        assert v2["end_frame"] == w.getnframes()
        assert w.readframes(441) == tracks[0]
        assert w.readframes(v2["start_frame"] - 441) == bytes(round(44100 * meta["gap_seconds"]) * 2)
        assert w.readframes(441) == tracks[1]
    with pytest.raises(FileExistsError):
        create_phone_preview(tmp_path, order[::-1], out)
    assert meta["sha256"] == hashlib.sha256(out.read_bytes()).hexdigest()


@pytest.mark.parametrize("bad", ["order", "missing", "rate", "width", "channels", "empty", "long", "truncated", "notwav", "unequal"])
def test_invalid_pair_never_creates_output(tmp_path, bad):
    wav(tmp_path / "reference.wav", bytes(882))
    dest = tmp_path / "preview.wav"
    order = ["reference", "candidate"]
    if bad == "order":
        order = ["candidate", "candidate"]
    if bad not in ("missing", "order"):
        wav(dest, bytes({"empty":0, "long":44100*60+2, "unequal":884}.get(bad, 882)),
            rate=48000 if bad == "rate" else 44100, channels=2 if bad == "channels" else 1,
            width=1 if bad == "width" else 2)
    if bad == "truncated":
        dest.write_bytes(dest.read_bytes()[:-2])
    if bad == "notwav":
        dest.write_bytes(b"not a wave")
    out = tmp_path / "listen.wav"
    with pytest.raises((FileNotFoundError, ValueError)):
        create_phone_preview(tmp_path, order, out)
    assert not out.exists()
