"""Measured dynamics are audition metadata, not modifications to a delivered take."""
import json
import subprocess
import sys

import numpy as np
import pytest
from scipy.io import wavfile
from scipy.signal import resample_poly

from tests.test_game_export import bank
from sfx_forge.event_workflow import _load_trace


def test_capture_cli(tmp_path, bank):
    trace, _, old, _, _, _ = bank
    data = json.loads(trace.read_text())
    data['events'] = [data['events'][0]]
    def audition(label):
        trace.write_text(json.dumps(data))
        out = tmp_path / label
        args = ['studio-events', str(trace), '--root', str(tmp_path), '--library', 'library',
                '--reference-track', str(old/'preview.wav'), '--json', '--out', str(out)]
        run = subprocess.run([sys.executable, '-m', 'sfx_forge.cli', *args], check=True,
                             capture_output=True, text=True)
        return out, json.loads(run.stdout)['playback']
    naked, before = audition('baseline')
    data['events'][0].update(gain=0.52, rate=0.985)
    captured, after = audition('captured')
    assert (naked/'reference.wav').read_bytes() == (captured/'reference.wav').read_bytes()
    assert before['comparison']['pair_sha256'] != after['comparison']['pair_sha256']
    a = before['assignments'][0]
    assert 'gain' not in a and 'rate' not in a
    assert after['assignments'][0] == dict(a, gain=0.52, rate=0.985)
    path = 'takes/dry/' + a['take']
    assert (captured/path).read_bytes() == (naked/path).read_bytes()
    sr, take = wavfile.read(captured/path)
    _, rendered = wavfile.read(captured/'preview.wav')
    expected = np.rint(resample_poly(take.astype(float), 200, 197)*.52).astype(np.int16)
    start = sr//20
    np.testing.assert_array_equal(rendered[start:start+len(expected)], expected)


@pytest.mark.parametrize(('key','value'), [('rate', .49), ('gain', 2.01), ('gain', True),
                                          ('rate', '1'), ('gain', None), ('rate', float('nan'))])
def test_invalid_playback(tmp_path, key, value):
    trace = tmp_path/'trace.json'
    trace.write_text(json.dumps({'format':'sfx-studio-event-trace-v1','duration_ms':500,
                                 'events':[{'at_ms':0,'cue':'foot','action':'step',key:value}]}))
    with pytest.raises(ValueError):
        _load_trace(trace)
