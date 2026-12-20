import pytest

from sd_server.native.layout import IGNORE, WAIT, Step, Stream, check_target, training_windows


class Codec:
    header = (1, 2)
    end = (3, 4)

    def results(self, texts):
        return (5, *map(int, texts))

    def image(self, frame):
        return (6,) * len(frame), frame

    def audio(self, samples):
        return (7,) * len(samples), samples

    def target(self, line):
        return tuple(map(ord, line))


def recording():
    for i in range(35):
        step = Step((i,) * (1 + i % 4), str(i) if i % 9 == 0 else None, (str(i),))
        yield step, (WAIT, 'say "好"', 'click 53,100', 'press enter', 'finish')[i % 5]


def supervised(windows):
    for window in windows:
        offset = 0
        for i, b in enumerate(window.blocks):
            end = offset + len(b.ids)
            if b.kind == 'target' and i >= window.loss_from:
                assert window.labels[offset:end] == b.ids
                yield window.blocks[:i], b
            else:
                assert window.labels[offset:end] == (IGNORE,) * len(b.ids)
            offset = end
        assert offset == len(window.input_ids) == len(window.labels)


def test_every_training_prefix_equals_live_cache_including_rebuilds():
    windows = list(training_windows(recording(), Codec(), 112, 16))
    assert len(windows) > 2
    assert all(len(w.input_ids) <= 112 for w in windows)
    assert any(b.kind == 'target' for b in windows[1].blocks[:windows[1].loss_from])
    stream = Stream(Codec(), 112, 16)
    cache = ()
    for i, ((step, line), (blocks, answer)) in enumerate(zip(recording(), supervised(windows), strict=True)):
        prefix = stream.observe(step)
        cache = (() if prefix.reset else cache) + prefix.delta
        assert blocks == prefix.blocks == cache
        assert blocks[-1].kind == 'audio'
        assert blocks[-1].payload == step.audio
        assert blocks[-2].kind == ('image' if step.frame is not None else 'results')
        audios = [b.payload[0] for b in blocks if b.kind == 'audio']
        assert audios == list(range(audios[0], i + 1))
        assert [b.ids[1] for b in blocks if b.kind == 'results'] == audios
        frames = [int(b.payload) for b in blocks if b.kind == 'image']
        assert frames == list(range(audios[0] // 9 * 9, i + 1, 9))
        assert answer == stream.finish(line)
        assert answer.ids == Codec().target(line) + Codec.end
        cache += (answer,)


def test_current_target_size_and_future_inputs_cannot_change_prefix():
    rows = list(recording())
    baseline = list(supervised(training_windows(rows, Codec(), 54, 16)))
    for i, (step, _) in enumerate(rows):
        changed = [*rows[:i], (step, 'say X'), (Step((999,), 'future', ('999',)), 'finish')]
        assert list(supervised(training_windows(changed, Codec(), 54, 16)))[i][0] == baseline[i][0]


def test_noncanonical_generated_tokens_reset_cache_without_truncating_history():
    stream = Stream(Codec(), 70, 16)
    reference = Stream(Codec(), 70, 16)
    for step, line in list(recording())[:3]:
        assert stream.observe(step) == reference.observe(step)
        canonical = reference.finish(line)
        raw = canonical.ids if step.audio[0] < 2 else (999,) + Codec.end
        assert stream.finish(line, generated_ids=raw) == canonical
    prefix = stream.observe(Step((3,)))
    assert prefix.reset
    assert prefix.delta == prefix.blocks == reference.observe(Step((3,))).blocks


def test_observation_and_answer_are_atomic():
    stream = Stream(Codec(), 21, 8)
    with pytest.raises(RuntimeError):
        stream.finish(WAIT)
    stream.observe(Step((1,)))
    with pytest.raises(RuntimeError):
        stream.observe(Step((2,)))
    with pytest.raises(ValueError, match='budget'):
        stream.finish('say too long')
    stream.finish(WAIT)
    with pytest.raises(ValueError, match='exceeds context'):
        stream.observe(Step((2,), 'f' * 12))


@pytest.mark.parametrize('line', ['', 'click button', 'press a\nfinish', 'say "ok"finish', 'press a\n', 'unknown', '<cancel>'])
def test_only_one_direct_command(line):
    with pytest.raises(ValueError):
        check_target(line, Codec())
