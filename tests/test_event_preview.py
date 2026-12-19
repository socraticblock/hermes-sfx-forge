from __future__ import annotations

import io
import json
import unittest
import wave

import numpy as np
from scipy.signal import resample_poly

from sfx_forge.core import RequestRejected
from sfx_forge.event_preview import (
    MAX_CUES, MAX_DURATION_MS, RATE, render_event_comparison, render_event_preview,
)


def _wav(signal, *, rate=RATE, channels=1, width=2):
    out = io.BytesIO()
    with wave.open(out, "wb") as wav:
        wav.setparams((channels, width, rate, 0, "NONE", "not compressed"))
        wav.writeframes(np.asarray(signal, dtype="<i2").tobytes())
    return out.getvalue()


def _samples(data):
    with wave.open(io.BytesIO(data), "rb") as wav:
        assert wav.getframerate() == RATE
        assert wav.getnchannels() == 1
        assert wav.getsampwidth() == 2
        return np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2")


def _tone(ms, hz=440, amp=5000):
    time = np.arange(ms * RATE // 1000) / RATE
    return np.rint(amp * np.sin(2 * np.pi * hz * time)).astype("<i2")


class TestEventPreview(unittest.TestCase):
    def test_exact_distinct_onsets_and_deterministic_bytes(self):
        hit = _tone(40)
        cues = [(100, _wav(hit)), (301, _wav(hit))]
        result, stats = render_event_preview(450, iter(cues))
        output = _samples(result)
        self.assertEqual(len(output), 19845)
        np.testing.assert_array_equal(output[4410:4410 + len(hit)], hit)
        np.testing.assert_array_equal(output[13274:13274 + len(hit)], hit)
        self.assertFalse(np.any(output[:4410]))
        self.assertEqual(stats["cue_count"], 2)
        self.assertEqual(stats["peak_trim_db"], 0.0)
        self.assertEqual((result, stats), render_event_preview(450, cues))
        json.dumps(stats, allow_nan=False)

    def test_contended_mix_uses_one_matching_global_trim(self):
        hit = _tone(140, hz=1750, amp=25000)
        wav = _wav(hit)
        before = render_event_preview(800, [(20, wav)])[0]
        result, stats = render_event_preview(800, [(20, wav)] + [(200, wav)] * 4)
        self.assertLess(stats["peak_trim_db"], -7.0)
        pcm = _samples(result)
        base = _samples(before)
        fade = 10 ** (stats["peak_trim_db"] / 20)
        np.testing.assert_allclose(pcm[882:882 + len(hit)], base[882:882 + len(hit)] * fade, atol=1)
        self.assertLessEqual(np.max(np.abs(resample_poly(pcm.astype(np.float64)/32768, 4, 1))),
                             10 ** (-1/20))
        self.assertLessEqual(stats["estimated_true_peak_dbtp"], -1.0)

    def test_tail_fades_at_scene_cut_without_moving_onset(self):
        hit = _tone(250, amp=9000)
        result, stats = render_event_preview(250, [(100, _wav(hit))])
        pcm = _samples(result)
        np.testing.assert_array_equal(pcm[4410:5000], hit[:590])
        self.assertEqual(pcm[-1], 0)
        self.assertEqual(stats["cropped_cue_count"], 1)
        self.assertEqual(stats["sample_count"], 11025)

    def test_bed_is_at_fixed_low_gain_and_never_looped(self):
        hit, bed = _tone(30, amp=4000), _tone(80, hz=150, amp=10000)
        result, stats = render_event_preview(300, [(200, _wav(hit))], ambience=_wav(bed))
        pcm = _samples(result)
        self.assertEqual(stats["ambience_gain_db"], -18.0)
        self.assertLessEqual(np.max(np.abs(pcm[:len(bed)])), 1260)
        self.assertFalse(np.any(pcm[len(bed):8820]))
        np.testing.assert_array_equal(pcm[8820:8820+len(hit)], hit)
        self.assertFalse(stats["ambience_cropped"])

    def test_already_processed_room_tail_can_exceed_dry_duration(self):
        tail = _tone(3480)
        result, stats = render_event_preview(4000, [(450, _wav(tail))])
        output = _samples(result)
        start = 19845
        np.testing.assert_array_equal(output[start:start + len(tail)], tail)
        self.assertEqual(stats["cropped_cue_count"], 0)

    def test_empty_scene_is_an_honest_silent_preview(self):
        result, stats = render_event_preview(300, [])
        self.assertFalse(np.any(_samples(result)))
        self.assertEqual(stats["cue_count"], 0)
        self.assertIsNone(stats["ambience_gain_db"])
        self.assertEqual(stats["estimated_true_peak_dbtp"], -120.0)

    def test_rejects_out_of_scope_or_invalid_wavs(self):
        data = _wav(_tone(35))
        cases = [
            (0, [(0, data)], None), (MAX_DURATION_MS + 1, [], None),
            (True, [], None), (200, None, None), (200, [data], None),
            (200, [(-1, data)], None), (200, [(200, data)], None),
            (200, [(True, data)], None), (200, [(0.2, data)], None),
            (200, [(0, data[:-2])], None), (200, [(0, data+b"xx")], None),
            (200, [(0, _wav(_tone(40), rate=48000))], None),
            (200, [(0, _wav(_tone(40), channels=2))], None),
            (200, [(0, _wav(_tone(4001)))], None),
            (200, [(0, data)], b"not a WAV"),
            (200, ((0, data) for _ in range(MAX_CUES+1)), None),
        ]
        for duration, cues, ambience in cases:
            with self.subTest(duration=duration, ambience=bool(ambience)):
                with self.assertRaises(RequestRejected):
                    render_event_preview(duration, cues, ambience=ambience)

class TestEventComparison(unittest.TestCase):
    def test_identical_cues_remain_identical_with_same_bed(self):
        stem = np.zeros(26460, dtype="<i2")
        hit = _tone(70, amp=5000)
        stem[4410:4410+hit.size] = hit
        bed = _wav(_tone(600, hz=177, amp=14000))
        cues = [(100, _wav(hit))]
        ref, candidate, stats = render_event_comparison(600, cues, reference=_wav(stem),
                                                        ambience=bed, ambience_gain_db=-12.5)
        self.assertEqual(ref, candidate)
        self.assertEqual(stats["ambience_gain_db"], -12.5)
        self.assertEqual(stats["sample_count"], 26460)
        self.assertEqual(stats["cue_count"], 1)
        self.assertEqual(stats["comparison"]["reference_sample_peak_dbfs"], stats["sample_peak_dbfs"])
        self.assertEqual((ref, candidate, stats),
                         render_event_comparison(600, cues, reference=_wav(stem),
                                                 ambience=bed, ambience_gain_db=-12.5))
        json.dumps(stats, allow_nan=False)

    def test_reference_peak_trims_candidate_by_the_same_factor(self):
        stem = np.zeros(22050, dtype="<i2")
        stem[:4410] = _tone(100, amp=32760)
        hit = _tone(42, amp=4800)
        ref, candidate, stats = render_event_comparison(500, [(200, _wav(hit))], reference=_wav(stem))
        report = stats["comparison"]
        gain = report["shared_gain_linear"]
        self.assertLess(gain, 1.0)
        self.assertEqual(stats["peak_trim_db"], report["shared_peak_trim_db"])
        np.testing.assert_array_equal(_samples(candidate)[8820:8820+hit.size],
                                      np.rint(hit * gain))
        for wav in (ref, candidate):
            pcm = _samples(wav).astype(np.float64)/32768
            self.assertLessEqual(np.max(np.abs(resample_poly(pcm,4,1))),10 ** (-1/20))
        self.assertLessEqual(report["reference_estimated_true_peak_dbtp"], -1.0)

    def test_level_warning_is_cue_only_and_preserves_the_gain(self):
        hit = _tone(100, amp=6000)
        stem = np.zeros(22050, dtype="<i2")
        stem[4410:4410+hit.size] = np.rint(hit / 2)
        bed = _wav(_tone(500, hz=240, amp=15000))
        _, _, stats = render_event_comparison(500, [(100, _wav(hit))], reference=_wav(stem),
                                              ambience=bed, ambience_gain_db=0)
        levels = stats["comparison"]["level_check"]
        self.assertAlmostEqual(levels["rms_gap_db"], 6.0, places=1)
        self.assertAlmostEqual(levels["peak_gap_db"], 6.0, places=1)
        self.assertIn("not loudness-matched", levels["warning"])
        self.assertEqual(stats["comparison"]["shared_gain_linear"], 1.0)

    def test_full_presentations_use_rate_and_end_fade_and_ignore_zero(self):
        cue = _wav(_tone(100))
        _, stats = render_event_preview(500, [(400, cue), (400, cue, {"rate": 2}),
                                               (0, cue, {"gain": 0}), (499, cue)])
        self.assertEqual(stats["fully_presented_indices"], [1])

    def test_candidate_peak_trims_quiet_reference_by_the_same_factor(self):
        stem = np.zeros(22050, dtype="<i2")
        stem[4410:6174] = _tone(40)
        wav = _wav(_tone(100, amp=24000))
        ref, candidate, stats = render_event_comparison(500, [(100, wav)]*3, reference=_wav(stem))
        gain = stats["comparison"]["shared_gain_linear"]
        self.assertLess(gain, 1.0)
        np.testing.assert_array_equal(_samples(ref)[4410:6174], np.rint(stem[4410:6174] * gain))
        self.assertLessEqual(stats["estimated_true_peak_dbtp"], -1.0)

    def test_equal_bed_in_silent_regions_and_explicit_fixed_gain(self):
        stem = np.zeros(17640, dtype="<i2")
        stem[8820:10143] = _tone(30, amp=5000)
        hit = _tone(20, amp=7000)
        bed = _tone(90, hz=123, amp=12000)
        ref, candidate, stats = render_event_comparison(
            400, [(250, _wav(hit))], reference=_wav(stem), ambience=_wav(bed), ambience_gain_db=-6)
        a, b = _samples(ref), _samples(candidate)
        np.testing.assert_array_equal(a[:8820], b[:8820])
        np.testing.assert_array_equal(a[500:1500], np.rint(bed[500:1500] * 10 ** (-6 / 20)))
        self.assertFalse(np.any(a[len(bed):8820]))
        self.assertEqual(stats["peak_trim_db"], 0.0)
        self.assertIsNotNone(stats["ambience_gain_db"])
        self.assertNotEqual(a.tolist(), b.tolist())

    def test_rejects_reference_format_length_and_gain(self):
        good = _wav(_tone(200))
        for ref in (None, _wav(_tone(100)), _wav(_tone(201)), good[:-2],
                    _wav(_tone(200), rate=48000), _wav(_tone(200), channels=2)):
            with self.assertRaises(RequestRejected):
                render_event_comparison(200, [], reference=ref)
        for gain in ("-18", False, float("nan"), float("inf"), -36.001, 0.01):
            with self.assertRaises(RequestRejected):
                render_event_comparison(200, [], reference=good, ambience_gain_db=gain)
        for gain in (-36, 0):
            render_event_comparison(200, [], reference=good, ambience_gain_db=gain)
