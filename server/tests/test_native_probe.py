from types import SimpleNamespace

import numpy as np
import pytest

from native_probe import SAMPLES, WRAPS, arrange, forward, grade, projections, summarize
from sd_server.native.layout import WAIT, Block, Step, Stream


class Encoder:
    header = (10,)
    end = (11,)
    tokenizer = SimpleNamespace(decode=lambda ids, **opts: ''.join(chr(i) for i in ids))

    def __init__(self, seconds=0):
        self.history = seconds
        self.past = 0

    def target(self, text):
        return tuple(map(ord, text))

    def results(self, texts):
        return (12,)

    def image(self, frame):
        return (13,), None

    def audio(self, wave):
        n = len(wave) // 1600
        values = np.full((n, 1), int(wave.sum()) + self.past)
        if self.history:
            self.past += int(wave.sum())
        return (14,) + (0,) * n + (15, 16), ((1, values),)


def test_audio_positions_match_and_prefix_controls_never_read_a_later_step():
    x = np.ones(3 * SAMPLES, np.float32)
    left, right, a = projections(Encoder, x)
    x[-SAMPLES:] *= 2
    _, _, b = projections(Encoder, x)
    for name, chunks in a.items():
        assert len(chunks) == 3 and all(len(c) == 2 for c in chunks)
        assert np.array_equal(chunks[0], b[name][0]) == (name != "whole")
    assert left == (14,) and right == (15, 16)
    with pytest.raises(ValueError):
        projections(Encoder, x[1:])


def test_only_wrappers_or_audio_values_change_and_wait_matches_live_ids():
    enc = Encoder()
    image = Block("image", *enc.image(True))
    wave = np.ones(SAMPLES * 3, np.float32)
    left, right, a = projections(Encoder, wave)
    ids = {}
    seqs = {}
    for name in WRAPS:
        for chunks in a.values():
            seq = arrange(enc, image, left, right, chunks, name)
            tokens = tuple(token for block in seq.blocks for token in block.ids)
            assert ids.setdefault(name, tokens) == tokens
            assert seq.cuts[-1] == len(tokens) == len(seq.positions)
            assert seq.positions == tuple(sorted(set(seq.positions)))
            assert tokens[:3] == (10, 12, 13)
            assert [b.payload[0][1] is chunks[i] for i, b in enumerate(b for b in seq.blocks if b.kind == "audio")] == [True] * 3
            seqs[name] = seq
    assert ids["flat"] == (10, 12, 13, 14, 0, 0, 0, 0, 0, 0, 15, 16)
    assert ids["segments"] == (10, 12, 13) + (14, 0, 0, 15) * 3 + (16,)
    assert ids["empty"] == ids["gaps"] == tuple(ids["wait"][i] for i in seqs["gaps"].positions)
    stream = Stream(enc, 8192, 48)
    for i, samples in enumerate(wave.reshape(-1, SAMPLES)):
        p = stream.observe(Step(samples, True if i == 0 else None))
        stream.finish(WAIT)
    assert ids["wait"] == tuple(token for b in p.blocks for token in b.ids)


def test_prefill_chunks_are_slices_of_one_causal_sequence():
    x = np.arange(84).reshape(1, 21, 4)
    pos = (np.arange(21) * 2)[None]
    mask = np.triu(np.ones((1, 1, 21, 21)), 1)
    seen = []

    def llm(*, inputs_embeds, position_ids, attention_mask, past_key_values, **kwargs):
        start = 0 if past_key_values is None else past_key_values.get_seq_length()
        stop = start + inputs_embeds.shape[1]
        np.testing.assert_array_equal(position_ids, pos[:, start:stop])
        np.testing.assert_array_equal(attention_mask, mask[:, :, start:stop, :stop])
        seen.append(inputs_embeds)
        logits = SimpleNamespace(float=lambda: 0)
        return SimpleNamespace(past_key_values=SimpleNamespace(get_seq_length=lambda: stop),
                               logits=np.array([[logits]], dtype=object))

    for cuts in [(21,), (5, 11, 21)]:
        seen.clear()
        forward(llm, x, pos, mask, cuts)
        np.testing.assert_array_equal(np.concatenate(seen, axis=1), x)


def test_mentions_are_not_actions_and_swapped_targets_are_graded_by_position():
    enc = Encoder()
    result = grade(enc, enc.target("say Reset") + enc.end, "en", 0, 0)
    assert result["mention"] == "other" and not result["action"] and not result["hit"]
    both = grade(enc, enc.target("Reset or Send?"), "en", 0, 0)
    assert both["mention"] == "both" and both["invalid"]
    for swap in (0, 1):
        for target in (0, 1):
            row = grade(enc, enc.target("click 250,500") + enc.end, "zh", target, swap)
            assert row["hit"] == (target == swap)
    bad = grade(enc, enc.target("click 250,500\nfinish") + enc.end, "zh", 0, 0)
    assert bad["invalid"] and not bad["hit"]


def test_voice_flip_and_position_swap_have_different_denominators_from_step_counts():
    rows = []
    for lang in ("en", "zh"):
        for target in (0, 1):
            for swap in (0, 1):
                full = dict(mention="target" if target == 0 else "other", action=True, hit=swap == 0, invalid=False)
                probes = {key: dict(logits=[3.0, 1.0]) for key in ("name", "side")}
                rows.append(dict(lang=lang, target=target, swap=swap, full=full, probes=probes))
    result = summarize(rows, "full")
    assert result["voice_mention"] == 0 and result["swap_mention"] == 2
    assert result["voice_hit"] == 2 and result["swap_hit"] == 0
    assert result["name_margin"] == result["side_margin"] == 0
    with pytest.raises(ValueError):
        summarize(rows[:-1], "full")
