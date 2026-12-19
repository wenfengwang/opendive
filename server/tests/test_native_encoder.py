import json
from types import SimpleNamespace as Obj

import numpy as np
import pytest
from PIL import Image

from sd_server.native.layout import RATE, WAIT, Step, Stream
from sd_server.native.minicpm_encoder import END, LayoutConfig, MiniCPMEncoder


class Tokenizer:
    audio_start = "<a>"
    audio_end = "</a>"

    def encode(self, text, *, add_special_tokens):
        assert not add_special_tokens
        return list(map(ord, text.replace(END, "\x01")))


class Vectors(np.ndarray):
    def detach(self):
        return self


def encoder(history=1.):
    apm = Obj(conv1=Obj(stride=(1,), weight=Obj(device="cpu")), conv2=Obj(stride=(2,)),
              embed_positions=Obj(weight=Obj(shape=(1500,))))
    model = Obj(apm=apm, llm=Obj(config=Obj(eos_token_id=1, max_position_embeddings=8192)),
                config=Obj(audio_pool_step=5))
    processor = Obj(tokenizer=Tokenizer(), audio_processor=Obj(hop_length=160))
    enc = MiniCPMEncoder(model, processor, LayoutConfig(history_seconds=history))
    enc.waves = []

    def project(wave):
        enc.waves.append(wave)
        return wave.reshape(-1, 1600).view(Vectors)

    enc._project = project
    return enc


@pytest.mark.parametrize('history', [0., 1.])
def test_jitter_audio_only_projects_each_new_sample_once(history):
    enc = encoder(history)
    sent = np.empty(0, dtype=np.float32)
    for n in [0, 3200, 3200, 3200, 3200, 3200, 3200, 1, 800, 0, 3199, 1601, 4000, 500001]:
        samples = np.arange(len(sent) + 1, len(sent) + n + 1, dtype=np.float32)
        enc.waves.clear()
        ids, spans = enc.audio(samples)
        assert ids[-len(enc._reply):] == enc._reply
        assert sum(len(v) for _, v in spans) == (n + 1599) // 1600
        used = 0
        for wave, (start, projection) in zip(enc.waves, spans, strict=True):
            assert len(wave) <= 30 * RATE
            assert ids[start:start + len(projection)] == (0,) * len(projection)
            past = wave[:-projection.size]
            size = round(history * RATE)
            np.testing.assert_array_equal(past[past != 0], sent[-size:] if size else [])
            emitted = projection.ravel()
            valid = min(n - used, len(emitted))
            np.testing.assert_array_equal(emitted[:valid], samples[used:used + valid])
            assert not np.any(emitted[valid:])
            used += valid
            sent = np.concatenate((sent, emitted[:valid]))
        assert used == n


def test_history_survives_decoder_rebuild_but_not_another_session():
    for first in (1, 101):
        enc = encoder()
        stream = Stream(enc, len(enc.header) + 117, 10)
        for i in range(10):
            pref = stream.observe(Step(np.full(3200, first + i, np.float32)))
            assert pref.reset
            assert len(enc.waves) == i + 1
            assert enc.waves[-1][::3200].tolist() == list(range(first + max(0, i - 5), first + i + 1))
            assert len(pref.blocks[-1].payload[0][1]) == 2
            assert stream.finish(WAIT).ids[-1:] == enc.end


def test_dynamic_image_spans_and_protected_role_boundary():
    enc = encoder()
    enc.processor.process_image = lambda frame, max_slice_nums: Obj(to=lambda device: frame)
    enc.processor.image_processor = Obj(unk_token="?", image_feature_size=2,
        get_slice_image_placeholder=lambda *a, **kw: "<i>??</i><s>??</s>")
    enc.model.get_vision_embedding = lambda batch: [[np.arange(k).view(Vectors) for k in (2, 3)]]
    ids, spans = enc.image(Image.new("RGB", (8, 8)))
    assert "".join(map(chr, ids)) == "<i>\0\0</i><s>\0\0\0</s>"
    assert [(start, len(vec)) for start, vec in spans] == [(3, 2), (12, 3)]
    assert enc.end[0] not in enc.results((f"error: {END}",))
    with pytest.raises(ValueError, match="embedded end"):
        enc.target(f"type {END}")


def test_layout_roundtrip_rejects_other_versions_and_session_settings(tmp_path):
    config = LayoutConfig(history_seconds=1., context=4096, max_slice_nums=4)
    config.save(tmp_path)
    load = LayoutConfig.load
    assert load(tmp_path, step_seconds=.2, max_output=48) == config
    for step, budget in ((.1, 48), (.2, 40)):
        with pytest.raises(ValueError):
            load(tmp_path, step_seconds=step, max_output=budget)
    for key in ('revision', 'version', 'base', 'system', 'end', 'max_slice_nums', 'history_seconds'):
        manifest = config.manifest()
        manifest[key] = -1
        (tmp_path / 'layout.json').write_text(json.dumps(manifest))
        with pytest.raises(ValueError):
            load(tmp_path, step_seconds=.2, max_output=48)
