"""Bounded, deterministic mono WAV audition of an already-resolved event timeline."""

from __future__ import annotations

import io
import math
from fractions import Fraction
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
LEVEL_WARNING_DB = 3.0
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


def _preview_length(duration_ms: int) -> int:
    if type(duration_ms) is not int or not 1 <= duration_ms <= MAX_DURATION_MS:
        raise RequestRejected(f"preview duration must be an integer in 1–{MAX_DURATION_MS} ms")
    return _samples(duration_ms)


def _mix_cues(duration_ms, length, cues):
    result = np.zeros(length, dtype=np.float64)
    count = cropped = 0
    complete = []
    fade_start = length - min(length, _samples(END_FADE_MS))
    try:
        events = iter(cues)
    except TypeError as exc:
        raise RequestRejected("preview cues must be (time_ms, WAV bytes) pairs") from exc
    for index, event in enumerate(events, start=1):
        if index > MAX_CUES:
            raise RequestRejected(f"preview accepts at most {MAX_CUES} cues")
        if not isinstance(event, (tuple, list)) or len(event) not in (2, 3):
            raise RequestRejected(f"cue {index} must be a (time_ms, WAV bytes) pair")
        at_ms, data = event[:2]
        attrs = event[2] if len(event) == 3 else {}
        if not isinstance(attrs, dict) or set(attrs) - {"gain", "rate"}:
            raise RequestRejected(f"cue {index} has invalid playback settings")
        gain, rate = attrs.get("gain", 1), attrs.get("rate", 1)
        if (type(gain) not in (int, float) or not 0 <= gain <= 2
                or type(rate) not in (int, float) or not 0.5 <= rate <= 2):
            raise RequestRejected(f"cue {index} has invalid playback gain or rate")
        if type(at_ms) is not int or not 0 <= at_ms < duration_ms:
            raise RequestRejected(f"cue {index} must start within the preview at integer milliseconds")
        cue = _read_pcm(data, max_ms=MAX_CUE_MS, name=f"cue {index}")
        # Bound filter size even for long browser float representations.
        # Rate > 1 plays faster: fewer output frames, higher pitch.
        if rate != 1:
            speed = Fraction(str(rate)).limit_denominator(1000)
            cue = resample_poly(cue, speed.denominator, speed.numerator)
        if gain != 1:
            cue = cue * gain
        start = _samples(at_ms)
        usable = min(cue.size, length - start)
        result[start:start + usable] += cue[:usable]
        count += 1
        cropped += int(usable < cue.size)
        # Coverage certifies a complete non-silent placement, not that
        # somebody listened or that the bed did not mask it.
        if gain > 0 and start + cue.size <= fade_start and np.any(cue):
            complete.append((index - 1, float(np.max(np.abs(cue)))))

    return result, count, cropped, complete


def _read_bed(ambience, length, gain_db):
    if ambience is None:
        return None, False
    bed = _read_pcm(ambience, max_ms=MAX_DURATION_MS, name="ambience")
    usable = min(bed.size, length)
    cropped = usable < bed.size
    bed = bed[:usable]
    edge = min(usable // 2, _samples(BED_EDGE_FADE_MS))
    if edge:
        ramp = _fade(edge)
        bed[:edge] *= ramp
        bed[-edge:] *= ramp[::-1]
    return bed * 10 ** (gain_db / 20), cropped


def _finish_edges(result, bed):
    if bed is not None:
        result[:bed.size] += bed
    # One bounded fade on the audition copy only; source takes stay untouched.
    fade_count = min(result.size, _samples(END_FADE_MS))
    result[-fade_count:] *= _fade(fade_count)[::-1]


def _safe_gain(peak):
    return min(1.0, _PEAK_TARGET / peak) if peak else 1.0


def _encode_preview(result, gain):
    pcm = np.rint(result * gain * _PCM_SCALE).astype("<i2")
    sample_peak, true_peak = _peak(pcm.astype(np.float64) / _PCM_SCALE)
    if true_peak > 10 ** (PEAK_CEILING_DBTP / 20):
        raise RequestRejected("attained preview peak exceeds the safety ceiling")
    return _write_pcm(pcm), _db(sample_peak), _db(true_peak)


def _candidate_stats(duration_ms, length, cue_count, cropped, complete, bed, bed_cropped,
                     ambience_gain_db, shared_gain, sample_peak, true_peak):
    return {
        "duration_ms": duration_ms,
        "sample_count": length,
        "sample_rate": RATE,
        "cue_count": cue_count,
        "cropped_cue_count": cropped,
        "fully_presented_indices": [i for i, peak in complete if round(peak * shared_gain * _PCM_SCALE) > 0],
        "ambience": bed is not None,
        "ambience_gain_db": ambience_gain_db if bed is not None else None,
        "ambience_cropped": bed_cropped,
        "peak_ceiling_dbtp": PEAK_CEILING_DBTP,
        "peak_trim_db": _db(shared_gain),
        "sample_peak_dbfs": sample_peak,
        "estimated_true_peak_dbtp": true_peak,
    }


def render_event_preview(duration_ms, cues, *, ambience=None):
    """Mix fixed cue onsets and an optional unlooped −18 dB local bed.

    Cues are (integer milliseconds, WAV bytes), native mono signed 16-bit PCM.
    This measures digital peaks after one shared safety trim, not audibility
    in a particular listening environment or masking by the supplied bed.
    """
    length = _preview_length(duration_ms)
    result, count, cropped, complete = _mix_cues(duration_ms, length, cues)
    bed, bed_cropped = _read_bed(ambience, length, AMBIENCE_GAIN_DB)
    _finish_edges(result, bed)
    gain = _safe_gain(_peak(result)[1])
    wav, sample_peak, true_peak = _encode_preview(result, gain)
    return wav, _candidate_stats(duration_ms, length, count, cropped, complete, bed, bed_cropped,
                                 AMBIENCE_GAIN_DB, gain, sample_peak, true_peak)


def _comparison_levels(ref, candidate):
    # Compare cue-only signals over the same span, before the shared bed and
    # safety trim. RMS and sample peak describe the signal, not perception.
    rr, cr = (float(np.sqrt(np.mean(x * x))) for x in (ref, candidate))
    rp, cp = (float(np.max(np.abs(x))) for x in (ref, candidate))
    rms_gap = round(abs(_db(rr) - _db(cr)), 1) if rr and cr else None
    peak_gap = round(abs(_db(rp) - _db(cp)), 1) if rp and cp else None
    if bool(rr) != bool(cr):
        warning = "One cue-only version is silent. Check the tracks before choosing."
    elif not rr and not cr:
        warning = "Both cue-only versions are silent."
    elif max(rms_gap, peak_gap) >= LEVEL_WARNING_DB:
        warning = (f"Level mismatch: {rms_gap:.1f} dB RMS and {peak_gap:.1f} dB peak difference "
                   "before ambience. The mix was not loudness-matched.")
    else:
        warning = None
    return {"rms_gap_db": rms_gap, "peak_gap_db": peak_gap, "warning": warning}


def render_event_comparison(duration_ms, cues, *, reference, ambience=None,
                            ambience_gain_db=AMBIENCE_GAIN_DB):
    """Mix an explicit cue-only reference against the same-duration cue timeline.

    The reference must already use the same timeline, in mono native PCM16.
    A separately supplied, cue-free bed is applied identically to both sides.
    A single digital-peak safety gain is shared; no loudness matching is applied.
    """
    length = _preview_length(duration_ms)
    if type(ambience_gain_db) not in (float, int) or not -36 <= ambience_gain_db <= 0:
        raise RequestRejected("ambience gain must be a number from −36 to 0 dB")
    ambience_gain_db = float(ambience_gain_db)
    ref = _read_pcm(reference, max_ms=MAX_DURATION_MS, name="reference")
    if ref.size != length:
        raise RequestRejected(f"reference must have exactly {length} samples for this timeline")
    candidate, count, cropped, complete = _mix_cues(duration_ms, length, cues)
    levels = _comparison_levels(ref, candidate)
    bed, bed_cropped = _read_bed(ambience, length, ambience_gain_db)
    _finish_edges(ref, bed)
    _finish_edges(candidate, bed)
    gain = _safe_gain(max(_peak(ref)[1], _peak(candidate)[1]))
    ref_wav, ref_sample_peak, ref_true_peak = _encode_preview(ref, gain)
    wav, sample_peak, true_peak = _encode_preview(candidate, gain)
    stats = _candidate_stats(duration_ms, length, count, cropped, complete, bed, bed_cropped,
                             ambience_gain_db, gain, sample_peak, true_peak)
    stats["comparison"] = {
        "reference_sample_peak_dbfs": ref_sample_peak,
        "reference_estimated_true_peak_dbtp": ref_true_peak,
        "shared_peak_trim_db": _db(gain),
        "shared_gain_linear": gain,
        "level_check": levels,
    }
    return ref_wav, wav, stats
