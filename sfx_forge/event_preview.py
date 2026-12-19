"""Bounded, deterministic mono WAV audition of an already-resolved event timeline."""

from __future__ import annotations

import io
import math
import struct
import wave

import numpy as np
from scipy.signal import resample_poly

from .core import RequestRejected
from .qa import POLICY

RATE = int(POLICY["sample_rate"])
MAX_DURATION_MS = 30_000
MAX_CUE_MS = 4_000
MAX_CUES = 128
AMBIENCE_GAIN_DB = -18.0
END_FADE_MS = 20
BED_EDGE_FADE_MS = 10
PEAK_CEILING_DBTP = -1.0
OVERSAMPLE = 4
# Leave room for int16 rounding after estimating the 4× inter-sample peak.
_PEAK_TARGET = 10 ** (PEAK_CEILING_DBTP / 20) - 0.0001
_PCM_SCALE = 32768
_MAX_WAV_OVERHEAD = 64 * 1024


def _samples(ms: int) -> int:
    # Round to the nearest native sample, with half samples rounded up.
    return (ms * RATE + 500) // 1000


def _read_pcm(data: bytes, *, max_ms: int, name: str) -> np.ndarray:
    max_frames = _samples(max_ms)
    if (type(data) is not bytes or not 44 <= len(data) <= 2 * max_frames + _MAX_WAV_OVERHEAD
            or data[:4] != b"RIFF" or data[8:12] != b"WAVE"
            or int.from_bytes(data[4:8], "little") + 8 != len(data)):
        raise RequestRejected(f"{name} must be a bounded, complete PCM WAV")
    try:
        with wave.open(io.BytesIO(data), "rb") as wav:
            count = wav.getnframes()
            if (wav.getframerate() != RATE or wav.getnchannels() != 1
                    or wav.getsampwidth() != 2 or not 1 <= count <= max_frames):
                raise RequestRejected(f"{name} must be mono {RATE} Hz 16-bit PCM, at most {max_ms} ms")
            frames = wav.readframes(count)
    except (EOFError, wave.Error, struct.error, OverflowError) as exc:
        raise RequestRejected(f"cannot decode {name} PCM WAV") from exc
    if len(frames) != 2 * count:
        raise RequestRejected(f"{name} WAV data is truncated")
    return np.frombuffer(frames, dtype="<i2").astype(np.float64) / _PCM_SCALE


def _write_pcm(pcm: np.ndarray) -> bytes:
    output = io.BytesIO()
    with wave.open(output, "wb") as wav:
        wav.setparams((1, 2, RATE, len(pcm), "NONE", "not compressed"))
        wav.writeframes(pcm.astype("<i2", copy=False).tobytes())
    return output.getvalue()


def _fade(samples: int) -> np.ndarray:
    if samples == 1:
        return np.zeros(1)
    return 0.5 - 0.5 * np.cos(np.linspace(0, np.pi, samples))


def _peak(pcm: np.ndarray) -> tuple[float, float]:
    sample = float(np.max(np.abs(pcm)))
    # Include native samples in the ceiling check as interpolation is approximate.
    intersample = float(np.max(np.abs(resample_poly(pcm, OVERSAMPLE, 1))))
    return sample, max(sample, intersample)


def _db(value: float) -> float:
    return round(20 * math.log10(max(value, 1e-6)), 4)


def render_event_preview(duration_ms, cues, *, ambience=None):
    """Mix fixed cue onsets and an optional unlooped −18 dB local bed.

    Cues are (integer milliseconds, WAV bytes), native mono signed 16-bit PCM.
    This measures digital peaks after one shared safety trim, not audibility
    in a particular listening environment or masking by the supplied bed.
    """
    if type(duration_ms) is not int or not 1 <= duration_ms <= MAX_DURATION_MS:
        raise RequestRejected(f"preview duration must be an integer in 1–{MAX_DURATION_MS} ms")
    length = _samples(duration_ms)
    result = np.zeros(length, dtype=np.float64)
    count = cropped = 0
    try:
        events = iter(cues)
    except TypeError as exc:
        raise RequestRejected("preview cues must be (time_ms, WAV bytes) pairs") from exc
    for index, event in enumerate(events, start=1):
        if index > MAX_CUES:
            raise RequestRejected(f"preview accepts at most {MAX_CUES} cues")
        if not isinstance(event, (tuple, list)) or len(event) != 2:
            raise RequestRejected(f"cue {index} must be a (time_ms, WAV bytes) pair")
        at_ms, data = event
        if type(at_ms) is not int or not 0 <= at_ms < duration_ms:
            raise RequestRejected(f"cue {index} must start within the preview at integer milliseconds")
        cue = _read_pcm(data, max_ms=MAX_CUE_MS, name=f"cue {index}")
        start = _samples(at_ms)
        usable = min(cue.size, length - start)
        result[start:start + usable] += cue[:usable]
        count += 1
        cropped += int(usable < cue.size)

    bed_cropped = False
    if ambience is not None:
        bed = _read_pcm(ambience, max_ms=MAX_DURATION_MS, name="ambience")
        usable = min(bed.size, length)
        bed_cropped = usable < bed.size
        bed = bed[:usable]
        edge = min(usable // 2, _samples(BED_EDGE_FADE_MS))
        if edge:
            ramp = _fade(edge)
            bed[:edge] *= ramp
            bed[-edge:] *= ramp[::-1]
        result[:usable] += bed * 10 ** (AMBIENCE_GAIN_DB / 20)

    # One bounded fade on the audition copy only; source takes stay untouched.
    fade_count = min(length, _samples(END_FADE_MS))
    result[-fade_count:] *= _fade(fade_count)[::-1]
    _, true_peak = _peak(result)
    gain = min(1.0, _PEAK_TARGET / true_peak) if true_peak else 1.0
    pcm = np.rint(result * gain * _PCM_SCALE).astype("<i2")
    sample_peak, true_peak = _peak(pcm.astype(np.float64) / _PCM_SCALE)
    if true_peak > 10 ** (PEAK_CEILING_DBTP / 20):
        raise RequestRejected("attained preview peak exceeds the safety ceiling")
    stats = {
        "duration_ms": duration_ms,
        "sample_count": int(pcm.size),
        "sample_rate": RATE,
        "cue_count": count,
        "cropped_cue_count": cropped,
        "ambience": ambience is not None,
        "ambience_gain_db": AMBIENCE_GAIN_DB if ambience is not None else None,
        "ambience_cropped": bed_cropped,
        "peak_ceiling_dbtp": PEAK_CEILING_DBTP,
        "peak_trim_db": _db(gain),
        "sample_peak_dbfs": _db(sample_peak),
        "estimated_true_peak_dbtp": _db(true_peak),
    }
    return _write_pcm(pcm), stats
