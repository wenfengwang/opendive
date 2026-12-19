import json
import wave

import numpy as np
import pytest
from PIL import Image

from native_data.sample import sample
from native_train.data import read_steps
from sd_server.native.layout import WAIT, Step, Stream, training_windows


class Markers:
    header = (1,)
    end = (2,)

    def results(self, texts):
        return tuple(map(ord, ''.join(texts)))

    def image(self, frame):
        return (3,), frame.getpixel((160, 90))

    def audio(self, samples):
        assert samples.dtype == np.float32
        return (4,), samples.tobytes()

    def target(self, line):
        return tuple(map(ord, line))


@pytest.mark.parametrize('lang', ['zh', 'en'])
def test_recorded_prefixes_against_live_markers(tmp_path, lang):
    root = sample(tmp_path, lang)
    windows = list(training_windows(read_steps(root), Markers(), 64, 16))
    prefixes = [(w.blocks[:i], b) for w in windows for i, b in enumerate(w.blocks)
                if i >= w.loss_from and b.kind == 'target']
    assert len(prefixes) == 6
    stream = Stream(Markers(), 64, 16)
    for i, (blocks, answer) in enumerate(prefixes):
        frame = None
        if i in (0, 3):
            frame = Image.new('RGB', (320, 180), '#928c86' if i == 0 else '#fcb940')
        live = Step(np.full(3200, (i + 1) / 32768, np.float32), frame, ('succeeded',) if i in (3, 5) else ())
        assert stream.observe(live).blocks == blocks
        line = {2: 'click 500,500', 4: 'say 已点亮' if lang == 'zh' else 'say Lit up'}.get(i, WAIT)
        assert stream.finish(line) == answer


def test_future_media_does_not_change_past_and_invalid_timing_fails(tmp_path):
    root = sample(tmp_path, 'zh')
    first = list(training_windows(read_steps(root), Markers(), 1024, 16))[0]
    path = root / 'audio.wav'
    with wave.open(str(path)) as audio:
        params, pcm = audio.getparams(), audio.readframes(3 * 3200)
    with wave.open(str(path), 'wb') as audio:
        audio.setparams(params)
        audio.writeframes(pcm + b'\xff\x7f' * (3 * 3200))
    (root / 'frames/601.png').write_bytes((root / 'frames/0.png').read_bytes())
    second = list(training_windows(read_steps(root), Markers(), 1024, 16))[0]
    stop = [i for i, b in enumerate(first.blocks) if b.kind == 'target'][2] + 1
    assert first.blocks[:stop] == second.blocks[:stop]
    assert first.blocks[stop:] != second.blocks[stop:]
    assert sum(b.kind == 'image' for b in second.blocks) == 1
    path = root / 'steps.jsonl'
    rows = list(map(json.loads, path.read_text().splitlines()))
    rows[2]['frame'] = 'frames/601.png'
    path.write_text(''.join(json.dumps(row) + '\n' for row in rows))
    with pytest.raises(ValueError, match='alignment'):
        list(read_steps(root))
