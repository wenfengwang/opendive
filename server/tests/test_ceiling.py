import json
from copy import deepcopy
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from ceiling.__main__ import adapter, arguments, live, summarize
from ceiling.cases import build, cases, fingerprint
from ceiling.commands import decode, instruction
from ceiling.inputs import LOCK, prepare, speech
from ceiling.loop import classify, episode
from ceiling.minicpm import answer, chat
from ceiling.outcomes import diagnose
from closed_loop.tasks import TASKS, Obs, contains
from native_data.capture import digest
from native_data.episode import dump
from native_data.isolation import Boundary, Excluded
from native_data.script import Line
from native_data.sound import clip_path
from voices.audio import write_wav


def test_lock_and_terminal_state():
    suite = cases()
    assert fingerprint(suite) == LOCK
    assert len({c.task.id for c in suite}) == len({c.task.utterance for c in suite}) == 18
    assert not {c.task.id for c in suite} & TASKS.keys()
    for c in suite:
        assert not c.task.done(Obs({}, {}))
        if not c.submission:
            continue
        assert c.page.spec == build(c.page.family, c.task.lang, 'single').page.spec
        saved = dict(ready=True, key=c.page.key, sort={'list': '2'}, values=c.submission, pressed=['save'], submits={'save': c.submission})
        assert c.task.done(Obs(saved, {}))
        for change in [dict(pressed=['save', 'save']), dict(submits={'save': c.page.init}), dict(modal='confirm'),
                       dict(values={**c.submission, 'mode': 'm0'})]:
            assert not c.task.done(Obs({**saved, **change}, {}))


def reply(raw, **overrides):
    return {**decode(raw), 'new_tokens': 3, 'max_new_tokens': 4096, 'truncated': False, **overrides}


@pytest.mark.parametrize('bad', ['click -1,2', 'click 1001,2', 'click 1.0,3', 'scroll -0', 'scroll 0001', 'scroll +10',
                                 'scroll 1001', 'click 350,230\nfinish', 'click "Vault"', 'click 00,0', 'finish now'])
def test_reject_without_grounding_or_clamping(bad):
    assert classify(reply(bad)) == 'parse_error'
    assert classify(reply(bad, line=bad)) == 'parse_error'


def test_adapter_limits(monkeypatch):
    assert classify(reply('click 1000,0')) == 'action'
    assert classify(reply('scroll -1000')) == 'action'
    assert classify(reply('<think>reason</think>\nfinish')) == 'finish'
    assert instruction(('click 1,2', 'scroll -10')).endswith('click 1,2\nscroll -10\nUser request: ')
    monkeypatch.setattr('ceiling.minicpm.factory.audio', False)
    with pytest.raises(ValueError, match='not applicable'):
        adapter('ceiling.minicpm:factory', 'audio')
    with pytest.raises(SystemExit):
        arguments(['--arm', 'audio', '--exclude', 'a', '--pilot', 'b', '--model', '.', '--model-version', 'v', '--out', 'c', '--gpu-use', 'shared'])


class Tokens:
    ids = ['!', 'finish', '<|im_end|>', '<|endoftext|>', '<|tts_eos|>', '<|tts_', 'eos|>', '<think>', 'private', '</think>']

    def convert_tokens_to_ids(self, item):
        return self.ids.index(item)

    def decode(self, ids, **opts):
        assert opts == dict(skip_special_tokens=False, clean_up_tokenization_spaces=False)
        return ''.join(self.ids[i] for i in ids)


def test_standard_chat_and_decoder_count():
    img = Image.new('RGB', (4, 4))
    waveform = np.zeros(123, np.float32)
    received = []

    def generate(**opts):
        assert not opts['do_sample'] and opts['num_beams'] == 1 and opts['max_new_tokens'] == 2
        return SimpleNamespace(sequences=np.array([[1, 2]]))

    def respond(msgs, **opts):
        assert not opts['do_sample'] and opts['num_beams'] == 1 and 'sampling' not in opts
        assert opts['enable_thinking'] and opts['use_tts_template'] and not opts['generate_audio'] and opts['return_prompt']
        received.append(msgs[0]['content'])
        _, prefix, request = received[-1]
        payload = request if isinstance(request, str) else '<audio>./</audio>'
        llm.generate(inputs_embeds=np.zeros((1, 10, 3)), num_beams=1, do_sample=False, eos_token_id=[2, 3])
        return 'click 2,3', f'<image>./</image>\n{prefix}\n{payload}<|im_end|>\n<|im_start|>assistant\n<|tts_bos|>'

    llm = SimpleNamespace(config=SimpleNamespace(max_position_embeddings=12), generate=generate)
    templates = set()
    for request in ['private request', waveform]:
        result = chat(SimpleNamespace(chat=respond, llm=llm, _decode_text=None), Tokens(), image=img, request=request, history=())
        assert result['new_tokens'] == result['max_new_tokens'] == 2
        assert not result['truncated'] and result['line'] == result['raw'] == 'finish'
        templates.add(result['template_sha256'])
        assert llm.generate is generate
    assert len(templates) == 1
    assert received == [[img, instruction(()), 'private request'], [img, instruction(()), waveform]]


@pytest.mark.parametrize('ids', [[1], [1, 0], [1, 4], [], [7, 1, 9, 1]])
def test_unterminated_never_dispatches(ids):
    result = answer(Tokens(), ids, 4096)
    assert classify(result) == 'truncated' and not result['raw'] and result['line'] is None


def test_id_zero_and_special_token_boundaries():
    assert answer(Tokens(), [1, 0, 2], 3)['raw'] == 'finish!'
    assert classify(answer(Tokens(), [4, 2], 2)) == 'empty_template'
    assert classify(answer(Tokens(), [2], 1)) == 'empty'
    valid = answer(Tokens(), [7, 8, 9, 1, 4, 3], 6)
    assert valid['raw'] == 'finish' and valid['tts_separator'] and valid['line'] == 'finish'
    assert 'private' not in dump(valid) and len(valid['generation_sha256']) == 64
    for ids in ([1, 0, 2], [1, 4, 4, 2], [1, 4, 0, 2], [1, 5, 6, 2], [1, 2, 3], [7, 7, 1, 9, 1, 2]):
        assert answer(Tokens(), ids, 4096)['line'] is None
    assert decode('finish\x1c')['line'] is None
    assert decode('private</think>\nfinish\n', prefilled=True)['raw'] == '\nfinish\n'
    assert classify(reply('<think>private</think>')) == 'missing_final'
    assert classify(reply('<think></think>finish')) == 'empty_thinking'
    for raw in ('<think>private', '<think>private<think>x</think>finish', 'private</think>finish', '<think>x</think>finish</think>'):
        result = reply(raw)
        assert classify(result) == 'malformed_thinking' and 'private' not in dump(result)
    for flag in ('truncated', 'refusal', 'failure', 'unsupported'):
        assert classify(reply('finish', **{flag: True})) == flag


class Desk:
    def __init__(self, case):
        self.state = dict(key=case.page.key, ready=True, clicks=[], pressed=[], sort={}, values=case.page.init.copy())
        self.acts = []

    async def observe(self):
        order = ['c3', 'c1', 'c2', 'c0'] if self.state['sort'] else ['c0', 'c1', 'c2', 'c3']
        boxes = {k: (i * 128 - 10, 62, i * 128 + 10, 82) for i, k in enumerate(['h2', *order, 'm2', 'save', 'ok', 'back', 'm1'], 1)}
        return Obs(deepcopy(self.state), boxes), Image.new('RGB', (1280, 720), (len(self.acts), 0, 0))

    async def execute(self, cmd):
        obs, _ = await self.observe()
        key = next(k for k, box in obs.rects.items() if contains(box, cmd['at']))
        self.acts.append(key)
        s = self.state
        s['clicks'].append(dict(id=key))
        if key == 'h2':
            s['sort'] = {'list': '2'}
        elif key == 'save':
            s['modal'] = 'confirm'
        elif key == 'ok':
            s.update(modal=None, pressed=s['pressed'] + ['save'], submits={'save': s['values'].copy()})
        elif key == 'back':
            s['modal'] = None
        elif key in ('m1', 'm2'):
            s['values']['mode'] = key
        else:
            s['values'][key] = not s['values'][key]
        return {'status': 'succeeded'}


async def test_same_audio_text_closed_loop_and_recovery(tmp_path):
    case = build('screening', 'en', 'a')
    commands = [f'click {x}00,100' for x in (1, 2, 2, 5, 5, 5, 6, 7, 8)] + ['finish']
    data = np.arange(17, dtype=np.float32)
    rows = []
    for arm, expected in [('text', case.task.utterance), ('audio', data)]:
        desk = Desk(case)
        out = tmp_path / arm
        out.mkdir()

        def policy(*, request, image, history):
            assert np.array_equal(request, expected)
            assert image.getpixel((0, 0))[0] == len(history)
            assert history == tuple(commands[:len(history)])
            return reply(commands[len(history)])

        row = await episode(case, desk, policy, expected, out)
        rows.append(row)
        assert row['stop'] == 'finish' and row['success']
        assert row['steps'][1]['target_hit'] is False and row['steps'][2]['undone_extra'] == ['c3']
        assert row['steps'][5]['regained'] and row['steps'][3]['target_hit']
        assert desk.acts == ['h2', 'c3', 'c3', 'c0', 'c0', 'c0', 'm2', 'save', 'ok']
        saved = json.loads((out / 'episode.json').read_text())
        assert saved['outcome'] == diagnose(case, saved)
        assert [(e['step'], e['effects'], e['repaired_step']) for e in saved['outcome']['errors']] == [
            (2, ['extra:c3'], 3), (5, ['lost_goal:1'], 6)]
        summary = summarize([saved])['full']['outcomes']
        assert summary['first_error']['repaired_and_success']['k'] == summary['first_error']['episodes']['k'] == 1
        assert summary['after_first_done']['immediate_finish']['k'] == 1
    assert rows[0]['initial'] == rows[1]['initial']
    assert rows[0]['steps'][-2]['after'] == rows[1]['steps'][-2]['after']


async def clicks(tmp_path, sequence, last=None):
    case = build('screening', 'en', 'a')
    replies = iter([reply(f'click {x}00,100') for x in sequence] + [last or reply('finish')])
    return await episode(case, Desk(case), lambda **_: next(replies), case.task.utterance, tmp_path)


@pytest.mark.parametrize('extra,errors,success', [([1], [], True), ([5], [6], False), ([5, 5], [6], True),
                                                  ([7, 9], [], True), ([7, 8], [7], False), ([5, 5, 7, 8], [6, 9], False)])
async def test_actions_after_first_done_include_the_whole_tail(tmp_path, extra, errors, success):
    row = await clicks(tmp_path, [1, 5, 6, 7, 8, *extra])
    outcome = row['outcome']
    assert row['success'] is success and outcome['lost_final'] is not success
    assert row['stop'] == ('finish' if success else 'premature_finish')
    assert outcome['first_done_step'] == 5 and outcome['post_done_actions'] == list(range(6, 6 + len(extra)))
    assert outcome['post_done_errors'] == errors
    if extra == [7, 8]:
        assert not row['steps'][-2]['after_done'] and outcome['errors'][0]['effects'] == ['duplicate_submit']
    summary = summarize([row])['full']['outcomes']
    assert summary['success_without_further_action']['k'] == summary['after_first_done']['immediate_finish']['k'] == 0
    assert summary['after_first_done']['acted']['k'] == 1
    assert summary['after_first_done']['error']['k'] == bool(errors)
    if extra[:2] == [5, 5]:
        assert summary['first_error']['repaired']['k'] == 1
        assert summary['first_error']['repaired_and_success']['k'] == success


async def test_alternate_order_and_irreversible_submissions(tmp_path):
    row = await clicks(tmp_path, [2, 6, 7, 8, 1])
    assert row['success'] and not row['steps'][2]['reference_match'] and not row['outcome']['errors']
    row = await clicks(tmp_path, [1, 6, 7, 8, 5, 7, 8])
    assert not row['success'] and row['outcome']['first_done_step'] is None
    assert [(e['effects'], e['repaired_step']) for e in row['outcome']['errors']] == [
        (['wrong_submit'], None), (['duplicate_submit'], None)]


async def test_wrong_setting_before_goal_is_reached(tmp_path):
    row = await clicks(tmp_path, [10, 6, 1, 5, 7, 8])
    error, = row['outcome']['errors']
    assert error['effects'] == ['wrong_mode'] and error['repaired_step'] == 2 and row['success']


async def test_error_requires_its_own_input_and_repair(tmp_path):
    case = build('screening', 'en', 'a')
    original = await clicks(tmp_path, [1, 2, 5, 2, 6, 7, 8])
    assert original['outcome']['errors'][0]['repaired_step'] == 4
    assert summarize([original])['full']['outcomes']['first_error']['repaired_and_success']['k'] == 1

    def changed(index, **fields):
        row = deepcopy(original)
        row['steps'][index].update(fields)
        row['outcome'] = diagnose(case, row)
        summary = summarize([row])['full']
        assert summary['success']['k'] == summary['success']['n'] == 1
        assert summary['outcomes']['first_error']['repaired_and_success']['k'] == 0
        return summary['outcomes']

    before, after = [s['after'] for s in original['steps'][:2]]
    same = changed(1, after=dict(after, rgb_sha256=before['rgb_sha256']))
    assert same['first_error']['next_frame'] == {'same_pixels': 1}
    assert changed(1, after=dict(after, rgb_sha256=None))['first_error']['next_frame'] == {'unknown': 1}
    assert changed(2, input=before['frame'])['first_error']['next_frame'] == {'unknown': 1}
    assert changed(2, execution=None)['unknown'] == 1
    broken = changed(3, input=after['frame'])['first_error']
    assert broken['acted_on_changed_frame']['k'] == broken['repair_unlinked'] == 1


async def test_saved_frame_is_not_a_call_and_a_call_is_not_an_action(tmp_path):
    row = await clicks(tmp_path, [1] * 23 + [2])
    assert row['stop'] == 'step_limit' and row['steps'][-1]['after']['frame'] == '24.png'
    assert row['outcome']['errors'][0]['next_frame'] == 'no_call'
    row = await clicks(tmp_path, [1, 2], reply('click 200,100', truncated=True))
    assert row['stop'] == 'truncated' and row['outcome']['errors'][0]['next_frame'] == 'changed'
    assert summarize([row])['full']['outcomes']['first_error']['acted_on_changed_frame']['k'] == 0
    row = await clicks(tmp_path, [1] * 20 + [5, 6, 7, 8])
    assert row['success'] and row['stop'] == 'step_limit'
    summary = summarize([row])['full']['outcomes']
    assert summary['success_without_further_action']['k'] == 1 and not summary['after_first_done']['immediate_finish']['k']


@pytest.mark.parametrize('output,stop', [(reply(''), 'empty'), (reply('wait'), 'unsupported'), (reply('refuse'), 'refusal'),
                                          (reply('failure'), 'failure'), (reply('finish'), 'premature_finish'),
                                          (reply('click 100,100', truncated=True), 'truncated'), (reply('nothing'), 'parse_error')])
async def test_invalid_does_not_act(tmp_path, output, stop):
    case = cases()[0]
    desk = Desk(case)
    row = await episode(case, desk, lambda **_: output, case.task.utterance, tmp_path)
    assert row['stop'] == stop and not row['success'] and not desk.acts
    assert row['no_legal_output'] == (stop != 'premature_finish')


async def test_single_is_not_a_full_task(tmp_path):
    case = build('screening', 'zh', 'single')
    row = await episode(case, Desk(case), lambda **_: reply('click 400,100'), case.task.utterance, tmp_path)
    assert row['success'] and row['actions'] == 1
    assert summarize([row])['single']['success']['k'] == 1
    assert 'full' not in summarize([row]) and 'outcome' not in row and 'outcomes' not in summarize([row])['single']


async def test_no_autostop_or_target_correction(tmp_path):
    case = cases()[0]
    desk = Desk(case)

    async def execute(cmd):
        assert cmd['at'] == [1279, 719]
        return {'status': 'succeeded'}

    desk.execute = execute
    row = await episode(case, desk, lambda **_: reply('click 1000,1000'), case.task.utterance, tmp_path)
    assert row['stop'] == 'step_limit' and row['actions'] == 24 and not row['success']
    assert row['steps'][0]['boxes_hit'] == []


async def test_realtime_reuses_same_task_and_scorer(monkeypatch, tmp_path):
    case = cases()[0]
    ctx = SimpleNamespace(native=SimpleNamespace(config=lambda: 'native', last={'steps': [{'native': {'raw': 'private'}}]}))

    async def run(actual, task, cfg, rep, work):
        assert task is case.task and actual is ctx and cfg == 'native'
        return dict(task=task.id, success=False, commands=[], duration_after_speech_s=12., config={'max_after_speech': 25})

    monkeypatch.setattr('closed_loop.session.run_episode', run)
    row = await live(ctx, case, tmp_path, tmp_path)
    assert row['stop'] == 'no_response' and row['timing'] == ctx.native.last
    assert 'private' not in (tmp_path / 'episode.json').read_text()
    assert summarize([row])['full']['success']['k'] == 0


@pytest.mark.parametrize('success,unflagged', [(55, 41), (49, 31)])
def test_live_legacy_counts_are_not_recovery_evidence(success, unflagged):
    command = dict(command={'type': 'computer.click'}, grade='wrong', reason='after_done', status='succeeded', gate=None,
                   captured=1, started=1, finished=2)
    dropped = dict(command, gate='stale', status='skipped')
    rows = [dict(group='full', success=i < success, wall_s=3, stop='deadline', timing={'steps': [{'t': 2}, {'t': 3}]},
                 commands=[command if unflagged <= i < success else dropped]) for i in range(100)]
    result = summarize(rows)['full']
    assert result['success']['k'] == success and result['success']['n'] == 100
    observed = result['live_observations']
    assert observed['success_without_recorded_wrong_after_done']['k'] == unflagged
    assert observed['executed_wrong_after_done']['k'] == success - unflagged
    assert observed['recovery_unknown'] == 100 and 'outcomes' not in result
    rows[0]['commands'] = [dict(command, status='', finished=None)]
    assert summarize(rows)['full']['live_observations']['unknown_execution'] == 1


def test_private_roots_and_reservations(tmp_path):
    boundary = Boundary([])
    boundary.count = 116
    exclude = tmp_path / 'exclude.gz'
    boundary.export(exclude)
    suite = cases()
    pilot, later = tmp_path / 'pilot', tmp_path / 'later'
    for root, split in [(pilot, 'dev'), (pilot, 'train'), (later, 'train')]:
        path = root / split / 'native-1'
        path.mkdir(parents=True)
        text = suite[0].task.utterance if root == later else 'unrelated'
        (path / 'meta.json').write_text(dump(dict(split=split, id=path.name, task_ids=['other'], screen=[1280, 720])))
        turn = dict(text=text, voice_id='human-taken', speaker='user')
        (path / 'episode.json').write_text(dump(dict(success=True, utterances=[turn], speech_checks={'request': {'sha256': 'abc'}})))
        (path / 'steps.jsonl').write_text(dump(dict(target='<wait>')))
    assert prepare(suite, exclude, pilot, [], None)[1]['pilot']['episodes'] == 2
    with pytest.raises(Excluded):
        prepare(suite, exclude, pilot, [later], None)
    for voice in ('human-taken', 'human-future', 'kokoro-zf_xiaoyi-zh'):
        (tmp_path / 'index.json').write_text(dump({c.task.id: dict(voice_id=voice, dedicated=True) for c in suite}))
        with pytest.raises(ValueError, match='reserved voice'):
            prepare(suite, exclude, pilot, [], tmp_path, ['human-future'])


def test_audio_bound_to_exact_utterance_and_proof(tmp_path):
    case = cases()[0]
    line = Line(case.task.utterance, 'human-dedicated', 1.0)
    path = clip_path(tmp_path, line)
    (tmp_path / 'index.json').write_text(dump({case.task.id: dict(voice_id=line.voice, dedicated=True, consented=True)}))
    write_wav(path, np.full(16000, .05, np.float32))
    proof = dict(key=line.key, checker='reviewer', passed=True, error=0, sha256=digest(path.read_bytes()))
    path.with_suffix('.json').write_text(dump(proof))
    clips, info = speech([case], tmp_path, set(), set())
    assert info['source'] == 'human' and clips[line.text].shape == (16000,)
    for bad in [dict(error=1), dict(sha256='incorrect'), dict(key='other')]:
        path.with_suffix('.json').write_text(dump({**proof, **bad}))
        with pytest.raises(ValueError):
            speech([case], tmp_path, set(), set())
