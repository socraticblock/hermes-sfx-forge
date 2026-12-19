"""Offline recorded-Foley pilot. No network, new dependencies, or plugin registration."""

from __future__ import annotations

import hashlib
import io
import json
import math
import os
import re
from urllib.parse import urlsplit

import numpy as np
import scipy
from scipy.io import wavfile
from scipy.signal import resample_poly

from .core import RequestRejected
from .paths import atomic_write, open_pack, open_regular, pack_write_lock, validate_name, workspace_root
from .qa import POLICY, evaluate

RECIPE_FORMAT = "recorded-foley-recipe-v1"
PACK_FORMAT = "recorded-foley-pack-v1"
RENDERER_VERSION = "0.1.0"
RATE = int(POLICY["sample_rate"])
MAX_WAV = 16 * 1024 * 1024
MAX_RECIPE = 64 * 1024


def _require(ok, message):
    if not ok:
        raise RequestRejected(message)


def _object(value, fields, name):
    _require(isinstance(value, dict) and set(value) == set(fields.split()), f"invalid {name} fields")
    return value


def _integer(value, lo, hi, name):
    _require(type(value) is int and lo <= value <= hi, f"{name} must be an integer in {lo}..{hi}")
    return value


def _text(value, name):
    _require(isinstance(value, str) and bool(value.strip()) and len(value) <= 500
             and not any(ord(c) < 32 for c in value), f"invalid {name}")
    return value


def _sha(value):
    return hashlib.sha256(value).hexdigest()


def _unique_keys(pairs):
    result = dict(pairs)
    _require(len(result) == len(pairs), "duplicate keys in recipe")
    return result


def _read(fd, name, limit):
    with open_regular(fd, name, max_bytes=limit) as source:
        data = source.read(limit + 1)
    _require(len(data) <= limit, f"input exceeds limit: {name}")
    return data


def validate_recording_metadata(source_id, meta):
    """Validate submitted lineage fields; cannot independently establish rights."""
    required = set("title author url license license_url kind sha256".split())
    optional = {"acquired_from", "representation"}
    _require(isinstance(meta, dict) and required <= set(meta) <= required | optional,
             f"invalid source {source_id} fields")
    for k in ("title", "author", "url", "license_url"):
        _text(meta[k], k)
    if "representation" in meta:
        _require(meta["representation"] in ("original", "derived", "unknown"),
                 f"invalid input representation: {source_id}")
    for k in ("url", "license_url", "acquired_from"):
        if k not in meta:
            continue
        parsed = urlsplit(_text(meta[k], k))
        _require(parsed.scheme == "https" and bool(parsed.hostname) and not parsed.username
                 and not parsed.password, f"{k} must be a public HTTPS reference")
    _require(meta["kind"] == "recorded" and meta["license"] == "CC0-1.0",
             "pilot accepts only explicitly recorded CC0-1.0 audio")
    _require(isinstance(meta["sha256"], str) and re.fullmatch("[0-9a-f]{64}", meta["sha256"]),
             f"missing SHA-256: {source_id}")


def _source(fd, source_id, meta):
    validate_recording_metadata(source_id, meta)
    raw = _read(fd, source_id + ".wav", MAX_WAV)
    _require(_sha(raw) == meta["sha256"], f"source hash mismatch: {source_id}")
    try:
        rate, pcm = wavfile.read(io.BytesIO(raw))
    except (ValueError, OSError, EOFError, OverflowError) as exc:
        raise RequestRejected(f"cannot decode PCM WAV: {source_id}") from exc
    _require(8000 <= rate <= 96000 and pcm.ndim == 1 and pcm.size > 0
             and pcm.dtype.kind == "i" and pcm.dtype.itemsize in (2, 4),
             "pilot accepts mono 16/24/32-bit signed PCM WAV, 8–96 kHz")
    return rate, pcm


def _layer(layer, inputs):
    _object(layer, "source first end offset_ms gain_db", "layer")
    source = validate_name(layer["source"])
    _require(source in inputs, f"unknown source: {source}")
    sr, pcm = inputs[source]
    first = _integer(layer["first"], 0, pcm.size - 1, "first")
    end = _integer(layer["end"], first + 1, min(pcm.size, first + 2 * sr), "end")
    _require((end - first) * 1000 >= 20 * sr, "each source range must cover at least 20 ms")
    offset_ms = _integer(layer["offset_ms"], 0, 1500, "offset_ms")
    gain = layer["gain_db"]
    _require(type(gain) in (int, float) and -36 <= gain <= 6, "gain_db must be within -36..6")
    x = pcm[first:end].astype(np.float64) / float(1 << (8 * pcm.dtype.itemsize - 1))
    _require(float(np.max(np.abs(x))) < 0.999, f"source range exceeds the pilot headroom threshold (99.9% full scale): {source}")
    d = math.gcd(RATE, sr)
    if sr != RATE:
        x = resample_poly(x, RATE // d, sr // d)
    window = np.ones(x.size)
    fade_in, fade_out = RATE * 2 // 1000, RATE * 5 // 1000
    window[:fade_in] = np.linspace(0, 1, fade_in)
    window[-fade_out:] = np.linspace(1, 0, fade_out)
    x = (x - np.dot(x, window) / window.sum()) * window
    return int(round(offset_ms * RATE / 1000)), x * (10 ** (gain / 20))


def _take(take):
    _require(isinstance(take, dict) and set(take) in ({"id", "layers"}, {"id", "layers", "reason"}),
             "invalid take fields")
    if "reason" in take:
        _text(take["reason"], "take rationale")
    return take


def _render(take, inputs):
    _take(take)
    take_id = validate_name(take["id"])
    _require(isinstance(take["layers"], list) and 1 <= len(take["layers"]) <= 2,
             "a take needs one or two layers")
    rendered = [_layer(layer, inputs) for layer in take["layers"]]
    _require(rendered[0][0] == 0, "the primary layer must start at the start of the cue")
    n = max(offset + x.size for offset, x in rendered)
    _require(n <= 2 * RATE, "output may not exceed two seconds")
    y = np.zeros(n)
    for offset, x in rendered:
        y[offset:offset + x.size] += x
    _require(np.max(np.abs(y)) > 1e-4, f"take is effectively silent: {take_id}")
    true_peak = float(np.max(np.abs(resample_poly(y, int(POLICY["oversample"]), 1))))
    # Only reduce gain when necessary. Never make all takes equally loud by peak.
    if true_peak > 0.84:
        y *= 0.84 / true_peak
    pcm = np.rint(y * 32768).astype("<i2")
    qa = evaluate(pcm.astype(np.float64) / 32768, RATE, expected_samples=n)
    _require(qa["passed"], f"take failed delivery gate: {take_id}: {qa['failed_gates']}")
    buffer = io.BytesIO()
    wavfile.write(buffer, RATE, pcm)
    data = buffer.getvalue()
    entry = {"id": take_id, "file": take_id + ".wav", "sha256": _sha(data),
             "layers": take["layers"], "qa": qa}
    if "reason" in take:
        entry["reason"] = take["reason"]
    return data, entry


def prepare_foley(source_folder, *, root=None, curated_event=None, raw_recipe=None, curated_takes=3, layered_recipe=False):
    """Validate and render in memory without creating an output directory."""
    source_folder = validate_name(source_folder)
    root = workspace_root(root)
    with open_pack(root, source_folder) as (_, fd):
        if raw_recipe is None:
            raw_recipe = _read(fd, "manifest.json", MAX_RECIPE)
        _require(isinstance(raw_recipe, bytes) and len(raw_recipe) <= MAX_RECIPE,
                 "recipe exceeds size limit")
        try:
            recipe = json.loads(raw_recipe, object_pairs_hook=_unique_keys)
        except (ValueError, RecursionError) as exc:
            raise RequestRejected("invalid Foley recipe JSON") from exc
        _object(recipe, "format event sources takes", "recipe")
        _require(recipe["format"] == RECIPE_FORMAT, f"recipe format must be {RECIPE_FORMAT}")
        validate_name(recipe["event"])
        sources, takes = recipe["sources"], recipe["takes"]
        _require(isinstance(sources, dict) and 1 <= len(sources) <= 4, "one to four sources required")
        _require(isinstance(takes, list) and 1 <= len(takes) <= 6, "one to six takes required")
        if curated_event is not None:
            _require(recipe["event"] == curated_event, "curated set and recipe event do not match")
            _require(curated_takes in (1, 3) and len(takes) == curated_takes,
                     f"this curated set requires {curated_takes} recorded take(s)")
            if layered_recipe:
                _require(curated_takes == 1, "a layered mechanical recipe requires one take")
                _take(takes[0])
                _require(isinstance(takes[0]["layers"], list) and len(takes[0]["layers"]) == 2,
                         "a layered recording recipe requires two recorded layers")
            origins, ranges = set(), {}
            for take in ([] if layered_recipe else takes):
                _take(take)
                layers = take["layers"]
                _require(isinstance(layers, list) and len(layers) == 1,
                         "this request pilot requires one real recorded contact per take")
                layer = _object(layers[0], "source first end offset_ms gain_db", "curated contact")
                source_id = validate_name(layer["source"])
                _require(source_id in sources, f"unknown source: {source_id}")
                meta = sources[source_id]
                validate_recording_metadata(source_id, meta)
                origins.add((meta["author"], meta["url"]))
                # Different file IDs pointing to the same bytes are still one input timeline.
                intervals = ranges.setdefault(meta["sha256"], [])
                first = _integer(layer["first"], 0, 100_000_000, "first")
                end = _integer(layer["end"], first + 1, 100_000_000, "end")
                _require(not any(first < hi and lo < end for lo, hi in intervals),
                         "curated contacts must use separate source ranges")
                intervals.append((first, end))
            _require(layered_recipe or len(origins) == 1, "curated contacts must come from one credited recording")
        inputs = {validate_name(k): _source(fd, k, v) for k, v in sources.items()}
        rendered = [_render(take, inputs) for take in takes]
    entries = [entry for _, entry in rendered]
    _require(len({e["id"] for e in entries}) == len(entries), "duplicate take IDs")
    _require(len({e["sha256"] for e in entries}) == len(entries), "duplicate rendered takes")
    manifest = {"format": PACK_FORMAT, "event": recipe["event"], "sample_rate": RATE,
                "recipe_sha256": _sha(raw_recipe), "sources": sources, "takes": entries,
                "renderer_version": RENDERER_VERSION, "numpy": np.__version__,
                "scipy": scipy.__version__, "passed": True}
    return raw_recipe, manifest, {entry["file"]: data for data, entry in rendered}


def write_foley(prepared, folder, *, root=None, room_files=None):
    """Write a verified in-memory pack without replacing existing output."""
    _, manifest, audio = prepared
    root = workspace_root(root)
    payload = (json.dumps(manifest, indent=2, sort_keys=True, allow_nan=False) + "\n").encode()
    room_files = room_files or {}
    baked = {}
    for filename, data in room_files.items():
        if filename in ("space.json", "space-ir.wav"):
            _require(filename not in audio, "room filename conflicts with a dry take")
        else:
            _require(filename.startswith("baked/") and filename[6:] in audio,
                     "unexpected room output file")
            baked[filename[6:]] = data
    with open_pack(root, folder, create=True) as (out, fd), pack_write_lock(fd):
        # An unfinished pack or unrelated files are not a fresh output folder.
        _require(set(os.listdir(fd)) <= {".sfx-pack.lock"}, "refusing to overwrite a nonempty folder")
        for filename, data in audio.items():
            atomic_write(out / filename, lambda f, b=data: f.write(b), directory_fd=fd)
        for entry in manifest["takes"]:
            _require(_sha(_read(fd, entry["file"], MAX_WAV)) == entry["sha256"],
                     f"written bytes did not verify: {entry['file']}")
        for filename in ("space.json", "space-ir.wav"):
            if filename in room_files:
                atomic_write(out / filename, lambda f, b=room_files[filename]: f.write(b),
                             directory_fd=fd)
        if baked:
            os.mkdir("baked", mode=0o700, dir_fd=fd)
            baked_fd = os.open("baked", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            try:
                for filename, data in baked.items():
                    atomic_write(out / "baked" / filename, lambda f, b=data: f.write(b),
                                 directory_fd=baked_fd)
                    _require(_read(baked_fd, filename, MAX_WAV) == data,
                             f"written baked bytes did not verify: {filename}")
            finally:
                os.close(baked_fd)
        # This is the completion marker. Never publish a passing pack before readback.
        atomic_write(out / "manifest.json", lambda f: f.write(payload), directory_fd=fd)
    return manifest



def render_foley(source_folder, folder, *, root=None, curated_event=None):
    """Read an explicit local recipe, then write a separate no-overwrite pack."""
    _require(validate_name(source_folder) != validate_name(folder),
             "source and output folders must differ")
    return write_foley(prepare_foley(source_folder, root=root, curated_event=curated_event),
                       folder, root=root)
