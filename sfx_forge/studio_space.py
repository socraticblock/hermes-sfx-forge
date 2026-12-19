"""Small, offline procedural room responses, independent of the source take."""
from __future__ import annotations

from functools import lru_cache
import hashlib
import io

import numpy as np
from scipy.io import wavfile
from scipy.signal import butter, fftconvolve, resample_poly, sosfilt

from .core import RequestRejected
from .foley import RATE

SPACE_FORMAT = "sfx-studio-space-v1"
# Dimensions are listening directions, not claims about a measured room.
_PRESETS = {
    "dry": {"label": "Dry", "description": "The original, unprocessed recording."},
    "stone-corridor": {
        "label": "Stone Corridor", "description": "Close stone reflections and a short tail.",
        "duration_ms": 540, "decay_ms": 360, "diffuse_start_ms": 27, "lowpass_hz": 4100, "seed": 76,
        "early": ((13, .090), (27, -.061), (44, .049), (70, -.032), (105, .018)),
        "tail_energy": .15,
    },
    "vaulted-chamber": {
        "label": "Vaulted Chamber", "description": "Wider reflections and a longer, darker tail.",
        "duration_ms": 1480, "decay_ms": 1150, "diffuse_start_ms": 49, "lowpass_hz": 3100, "seed": 218,
        "early": ((26, .097), (47, -.087), (75, .060), (111, -.049), (165, .034), (231, -.022)),
        "tail_energy": .32,
    },
}


def space_names():
    return tuple(_PRESETS)


def list_spaces():
    return [{"id": key, "label": p["label"], "description": p["description"]}
            for key, p in _PRESETS.items()]


def _encode(samples):
    output = io.BytesIO()
    wavfile.write(output, RATE, np.rint(np.clip(samples, -1, 1) * 32767).astype("<i2"))
    return output.getvalue()


@lru_cache(maxsize=2)
def room_impulse(space):
    """Wet-only, mono PCM response at unity return gain. Dry lives apart."""
    if space not in ("stone-corridor", "vaulted-chamber"):
        raise RequestRejected("unknown room response")
    p = _PRESETS[space]
    size = round(RATE * p["duration_ms"] / 1000)
    entry = round(RATE * p["diffuse_start_ms"] / 1000)
    t = np.arange(size - entry) / RATE
    rng = np.random.default_rng(p["seed"])
    noise = sosfilt(butter(2, p["lowpass_hz"], fs=RATE, output="sos"),
                   rng.standard_normal(t.size))
    tail = noise * np.minimum(1, t / .012) * np.exp(-np.log(1000) * t / (p["decay_ms"] / 1000))
    tail *= p["tail_energy"] / np.linalg.norm(tail)
    response = np.zeros(size)
    response[entry:] = tail
    for delay, gain in p["early"]:
        # A small reflection cluster, with no impulse at time zero.
        at = round(RATE * delay / 1000)
        response[at:at + 3] += gain * np.array([.61, .29, .10])
    response[-256:] *= np.linspace(1, 0, 256)
    return _encode(response)


def baked_takes(audio, ir):
    """Mix the unchanged onset with the same wet IR used for browser playback."""
    _, pcm = wavfile.read(io.BytesIO(ir))
    h = pcm.astype(float) / 32768
    processed = {}
    for filename, wav in audio.items():
        rate, pcm = wavfile.read(io.BytesIO(wav))
        if rate != RATE or pcm.dtype != np.int16 or pcm.ndim != 1:
            raise RequestRejected("space bake requires studio mono PCM")
        x = pcm.astype(float) / 32768
        result = fftconvolve(x, h)
        result[:len(x)] += x
        # The first samples are dry until the physical arrival of the first tap.
        delay = int(np.flatnonzero(h)[0])
        copy_end = min(delay, len(x))
        result[:copy_end] = x[:copy_end]
        result[copy_end:delay] = 0
        processed[filename] = result
    # One shared safety trim preserves the relationship among takes.
    peak = max(float(np.max(np.abs(resample_poly(samples, 4, 1))))
               for samples in processed.values())
    gain = min(1., .80 / max(peak, 1e-12))
    return {name: _encode(samples * gain) for name, samples in processed.items()}, round(gain, 10)


def space_extras(audio, space="dry", *, bake=False):
    if space not in space_names() or type(bake) is not bool:
        raise RequestRejected("unknown space or bake option")
    if space == "dry":
        if bake:
            raise RequestRejected("a baked export requires a non-dry space")
        return {}, None
    ir = room_impulse(space)
    fields = {"format": SPACE_FORMAT, "id": space, "mode": "baked" if bake else "separate",
              "dry_gain": 1, "wet_gain": 1, "sample_rate": RATE,
              "ir_file": "space-ir.wav", "ir_sha256": hashlib.sha256(ir).hexdigest()}
    extras = {"space-ir.wav": ir}
    if bake:
        wet, gain = baked_takes(audio, ir)
        fields["baked_gain"] = gain
        fields["baked_takes"] = {f"baked/{name}": hashlib.sha256(wav).hexdigest()
                                 for name, wav in wet.items()}
        extras.update({f"baked/{name}": wav for name, wav in wet.items()})
    return extras, fields
