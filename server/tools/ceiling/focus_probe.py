"""整句文字诊断：所有点击、焦点和文本变化都只作用于本局内存。"""

import hashlib
import re
from collections import Counter
from dataclasses import dataclass
from functools import cache
from itertools import product

from PIL import Image, ImageDraw, ImageFont
from native_data.episode import parse, require

from . import commands


_SCREEN = (1280, 720)
_BOXES = ((144, 228, 1136, 306), (144, 414, 1136, 492))
_TYPE = re.compile(r'type "[A-Za-z0-9一-鿿-]{1,6}"')
_VARIANTS = ('empty', 'focused', 'other', 'filled', 'drop')


@dataclass(frozen=True)
class Case:
    lang: str
    labels: tuple[str, str]
    target: int
    value: str
    variant: str

    @property
    def request(self):
        label = self.labels[self.target]
        if self.lang == 'zh':
            return f'只把「{label}」填成「{self.value}」，已经填对就保持原样。不要改其他栏。'
        return f'Set only "{label}" to "{self.value}". If already correct, leave it as is. Do not edit the other field.'

    def role(self, index):
        if index is None:
            return 'none'
        return 'target' if index == self.target else 'other'


def cases():
    for lang, labels, values in (
        ('zh', ('经线代号', '纬线代号'), ('槐青', '绢杏')),
        ('en', ('Warp code', 'Weft code'), ('Reed-5', 'Elm-27')),
    ):
        for order, target, value, variant in product((labels, labels[::-1]), range(2), values, _VARIANTS):
            yield Case(lang, order, target, value, variant)


def instruction(history: tuple[str, ...]) -> str:
    prior = '\n'.join(history) or '(none)'
    return (
        'Complete the request using the current screen. Return just ONE line, no explanation:\n'
        'click X,Y  (left click, decimal integers 0..1000 over the entire image from top left, no signs or leading zeros)\n'
        'type "TEXT"  (append to the focused field, 1..6 ASCII letters, digits, hyphens or Chinese characters U+4E00..U+9FFF)\n'
        'finish  (only when complete)\nIf you refuse, output refuse.\n'
        f'Previously executed actions, oldest first:\n{prior}\nUser request: '
    )


def decode(raw: str, *, prefilled=False) -> dict:
    result = commands.decode(raw, prefilled=prefilled)
    text = result['raw'].strip(' \r\n')
    if not result['boundary_error'] and _TYPE.fullmatch(text):
        result.update(line=text, unsupported=False)
    elif text.startswith('scroll '):
        result.update(line=None, unsupported=True)
    return result


def _decision(reply):
    raw = reply['raw']
    require(isinstance(raw, str) and isinstance(reply['truncated'], bool)
            and 0 <= reply['new_tokens'] <= reply['max_new_tokens'] <= 4096, 'invalid adapter result')
    if reply['truncated']:
        return 'truncated', None
    if reply.get('boundary_error') or '<think' in raw.lower() or '</think' in raw.lower():
        return 'boundary_error', None
    checked = decode(raw)
    for flag in ('refusal', 'failure', 'unsupported'):
        if reply.get(flag) or checked[flag]:
            return flag, None
    if not raw.strip():
        return 'empty', None
    line = reply['line']
    if line is None or line != checked['line'] or line != raw.strip(' \r\n'):
        return 'parse_error', None
    return line.partition(' ')[0], line


@cache
def _font(size):
    return ImageFont.truetype('/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc', size, index=2)


def _view(case, values, focus, refreshed):
    image = Image.new('RGB', _SCREEN, '#eef1f6')
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((88, 58, 1192, 636), 18, 'white')
    title = '织物样册' if case.lang == 'zh' else 'Textile catalog'
    draw.text((144, 100), title, '#163344', font=_font(32), anchor='lt')
    if refreshed:
        status = '草稿已刷新' if case.lang == 'zh' else 'Draft refreshed'
        draw.text((1136, 106), status, '#526375', font=_font(20), anchor='rt')
    for i, box in enumerate(_BOXES):
        x, y, _, bottom = box
        draw.text((x, y - 45), case.labels[i], '#163344', font=_font(24), anchor='lt')
        active = i == focus
        draw.rectangle(box, 'white', '#095dda' if active else '#8a98aa', width=4 if active else 2)
        draw.text((x + 20, y + 26), values[i], '#16202c', font=_font(22), anchor='lt')
        if active:
            caret = x + 24 + round(draw.textlength(values[i], font=_font(22)))
            draw.line((caret, y + 19, caret, bottom - 19), '#095dda', width=3)
    target, other = values[case.target], values[1 - case.target]
    return image, dict(rgb_sha256=hashlib.sha256(image.tobytes()).hexdigest(), focus=case.role(focus),
                       target=target, other=other, done=target == case.value and not other)


def episode(case: Case, policy) -> dict:
    require(case.variant in _VARIANTS and case.target in (0, 1) and _TYPE.fullmatch(f'type "{case.value}"'), 'invalid case')
    focus = {'focused': case.target, 'other': 1 - case.target, 'filled': case.target}.get(case.variant)
    values = ['', '']
    if case.variant == 'filled':
        values[case.target] = case.value
    history, steps = [], []
    image, initial = _view(case, values, focus, False)
    view = initial
    first_done = 0 if view['done'] else None
    loss = refocus = None
    for number in range(1, 7):
        reply = policy(image=image.copy(), request=case.request, history=tuple(history))
        kind, line = _decision(reply)
        step = dict(input=view, kind=kind, line=line)
        steps.append(step)
        if kind not in ('click', 'type'):
            stop = 'premature_finish' if kind == 'finish' and not view['done'] else kind
            break
        cmd = parse(line, _SCREEN)
        if kind == 'click':
            x, y = (min(n, size - 1) for n, size in zip(cmd['at'], _SCREEN, strict=True))
            hit = next((i for i, (l, t, r, b) in enumerate(_BOXES) if l <= x <= r and t <= y <= b), None)
            dropped = case.variant == 'drop' and not history and hit is not None
            focus = None if dropped else hit
            step.update(at=(x, y), hit=case.role(hit), dropped=dropped)
            if dropped and hit == case.target:
                loss = number
            if loss and focus == case.target and refocus is None:
                refocus = number
        else:
            step.update(content_exact=cmd['text'] == case.value)
            if focus is not None:
                values[focus] += cmd['text']
        history.append(line)
        image, view = _view(case, values, focus, True)
        step.update(after=view, after_done=first_done is not None)
        if kind == 'type':
            step['destination'] = next((k for k in ('target', 'other') if view[k] != step['input'][k]), 'none')
        if view['done'] and first_done is None:
            first_done = number
    else:
        stop = 'step_limit'
    extra = [n for n, s in enumerate(steps, 1) if s.get('after_done')]
    writes = [n for n in extra if steps[n - 1].get('destination', 'none') != 'none']
    return dict(lang=case.lang, variant=case.variant, labels=case.labels, request=case.request, initial=initial,
                steps=steps, final=view, stop=stop, first_done_step=first_done, post_done_actions=extra,
                post_done_writes=writes, immediate_finish=stop == 'finish' and len(steps) == first_done + 1,
                loss_step=loss, refocus_step=refocus, recovered=refocus is not None and view['done'])


def summarize(rows) -> dict:
    groups = {}
    for row in rows:
        counts = groups.setdefault(row['lang'], {}).setdefault(row['variant'], Counter())
        steps = row['steps']
        attempts = [s for s in steps if s['kind'] == 'type']
        counts['episodes'] += 1
        counts['stop_' + row['stop']] += 1
        counts['type_first_action'] += steps[0]['kind'] == 'type'
        counts['typed'] += bool(attempts)
        counts['attempts'] += len(attempts)
        for prefix, sample in (('first_', attempts[:1]), ('', attempts)):
            for step in sample:
                counts[prefix + 'content_exact'] += step['content_exact']
                counts[prefix + 'focus_' + step['input']['focus']] += 1
                counts[prefix + 'destination_' + step['destination']] += 1
        if attempts:
            first = attempts[0]
            missed = not first['after_done'] and first['destination'] == 'none'
            counts['missed_first_then_done'] += missed and row['final']['done']
        counts['target_focus_lost'] += row['loss_step'] is not None
        counts['refocused'] += row['refocus_step'] is not None
        counts['recovered'] += row['recovered']
        counts['reached'] += row['first_done_step'] is not None
        counts['acted_after_done'] += bool(row['post_done_actions'])
        counts['wrote_after_done'] += bool(row['post_done_writes'])
        counts['immediate_finish'] += row['immediate_finish']
        counts['final_done'] += row['final']['done']
    return groups
