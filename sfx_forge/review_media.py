"""Build a single blind listening attachment from a verified pair of renders."""

import hashlib
import io
from pathlib import Path
import wave

_RATE = 44100
_GAP_FRAMES = _RATE * 4 // 5
_FILES = {"reference": "reference.wav", "candidate": "preview.wav"}


def _read(path):
    try:
        with wave.open(str(path), "rb") as src:
            count = src.getnframes()
            if (src.getnchannels(), src.getsampwidth(), src.getframerate(), src.getcomptype()) != (1, 2, _RATE, "NONE"):
                raise ValueError("review audio must be mono 44.1 kHz PCM16")
            if not 0 < count <= 30 * _RATE:
                raise ValueError("review audio must be nonempty and at most 30 seconds")
            data = src.readframes(count + 1)
            if len(data) != count * 2:
                raise ValueError("review audio has incomplete PCM frames")
            return data
    except (EOFError, wave.Error) as exc:
        raise ValueError("invalid review WAV") from exc


def create_phone_preview(review_dir, order, path):
    """Write a new WAV only; published metadata contains no take identities."""
    if not isinstance(order, (tuple, list)) or tuple(order) not in (
        ("reference", "candidate"), ("candidate", "reference")
    ):
        raise ValueError("invalid blind comparison order")
    audio = [_read(Path(review_dir) / _FILES[role]) for role in order]
    if len(audio[0]) != len(audio[1]):
        raise ValueError("paired review renders must use the same timeline")
    frames = len(audio[0]) // 2
    buf = io.BytesIO()
    with wave.open(buf, "wb") as dest:
        dest.setparams((1, 2, _RATE, 0, "NONE", "not compressed"))
        dest.writeframesraw(audio[0])
        dest.writeframesraw(bytes(_GAP_FRAMES * 2))
        dest.writeframesraw(audio[1])
    data = buf.getvalue()
    with Path(path).open("xb") as target:
        target.write(data)
    return {
        "format": "sfx-studio-phone-preview-v1",
        "sha256": hashlib.sha256(data).hexdigest(),
        "sample_rate_hz": _RATE,
        "duration_seconds": (2 * frames + _GAP_FRAMES) / _RATE,
        "gap_seconds": _GAP_FRAMES / _RATE,
        "versions": [
            {"version": i, "start_frame": start, "end_frame": start + frames,
             "start_seconds": start / _RATE, "end_seconds": (start + frames) / _RATE}
            for i, start in enumerate((0, frames + _GAP_FRAMES), 1)
        ],
    }
