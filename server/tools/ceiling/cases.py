"""Independent development pages on the closed-loop renderer. Nothing enters TASKS or the training sampler."""

import random
from dataclasses import asdict, dataclass, replace

from closed_loop.tasks import Task
from closed_loop.world import STATIC
from native_data.capture import digest
from native_data.episode import dump
from route_c import gen


@dataclass(frozen=True)
class Case:
    task: Task
    page: gen.GenTask
    submission: dict | None

    def progress(self, obs):
        goals = [g for stage in self.page.stages for g in stage]
        reached = [i for i, g in enumerate(goals) if gen.satisfied(g, obs)]
        wanted = {g.id for g in goals if isinstance(g, gen.Val)}
        values = obs.state.get('values', {})
        extra = [k for k, v in self.page.init.items() if k not in wanted and values.get(k, v) != v]
        return dict(reached=reached, total=len(goals), extra=extra, done=self.task.done(obs))


def build(domain, lang, variant):
    def t(en, zh):
        return zh if lang == 'zh' else en

    probe = variant == 'single'
    second = variant == 'b'
    key = digest(f'ceiling-1/{domain}/{lang}'.encode())[:16]
    p = gen.Page(random.Random(key), lang, gen.V.DOMAINS[0])
    theme = p.theme()
    theme['vars'].update(cols='1', width='960px', gap='12px', pad='12px', font='16px')
    paths = {}
    if domain == 'nursery':
        title = t('Glasshouse · Mist schedule', '玻璃花房 · 喷雾排班')
        zones = [t('Orchid East', '兰花东区'), t('Orchid West', '兰花西区'), t('Iris West', '鸢尾西区')]
        tabs = []
        for index, label in enumerate(zones):
            items = []
            for shift, name in enumerate([t('Dawn mist', '晨间喷雾'), t('Dusk mist', '傍晚喷雾')]):
                field = f'z{index}s{shift}'
                p.init[field] = False
                paths[field] = [('tab', 'area', f'area{index}')]
                items.append(dict(type='toggle', id=field, label=name, on=False))
            tabs.append(dict(id=f'area{index}', label=label, items=items))
        content = dict(type='tabs', id='area', tabs=tabs, active='area0')
        mode = t('Repeat', '重复周期')
        options = [t('Once', '仅一次'), t('Weekdays', '工作日'), t('Weekends', '周末')]
        if probe:
            request = t('Turn on dusk mist for the east orchid house.', '把兰花东区的傍晚喷雾打开。')
            fields = ['z0s1']
        elif second:
            request = t('Schedule dawn mist for both west houses on weekdays only. Save the schedule.',
                        '两个西区都要晨间喷雾，只在工作日重复，帮我保存排班。')
            fields = ['z1s0', 'z2s0']
        else:
            request = t('Save a weekend schedule with dusk mist for both orchid houses and dawn mist for the irises.',
                        '周末两片兰花区傍晚喷雾，鸢尾区早上喷雾，帮我保存排班。')
            fields = ['z0s1', 'z1s1', 'z2s0']
        goals = [gen.Val(k, 'toggle', True, (k,)) for k in fields]
        button = t('Save schedule', '保存排班')
    else:
        if domain == 'screening':
            title = t('Lantern · Film archive', '灯塔 · 影像档案')
            labels = [t('Film', '片名'), t('Cut', '版本'), t('Minutes', '时长')]
            entries = [(t('Red Kite', '红纸鸢'), t('Festival', '影展版'), 96), (t('Red Kite', '红纸鸢'), t('Studio', '制片版'), 78),
                       (t('Blue Kite', '蓝纸鸢'), t('Festival', '影展版'), 84), (t('Blue Kite', '蓝纸鸢'), t('Studio', '制片版'), 62)]
            mode = t('Delivery', '交付方式')
            options = [t('Preview', '预览'), t('Local copy', '本地副本'), t('Vault', '档案库')]
            button = t('Export', '导出')
            if probe:
                request = t('Just check the festival cut of Blue Kite.', '只勾选蓝纸鸢的影展版。')
                selected = [2]
            elif second:
                request = t('Sort by minutes and export the shortest cut of each film as a local copy.',
                            '按时长排序，每部片子只要最短的版本，导出成本地副本。')
                selected = [1, 3]
            else:
                request = t('Sort by minutes. Export just the festival cuts longer than ninety minutes to the vault.',
                            '按时长排一下，只把超过九十分钟的影展版导出到档案库。')
                selected = [0]
        else:
            title = t('Waystation · Parcel desk', '驿站 · 包裹调度')
            labels = [t('Dock', '码头'), t('Cargo', '货物'), t('Weight', '重量')]
            entries = [(t('North Pier', '北港'), t('Gauze', '纱布'), 18), (t('South Pier', '南港'), t('Gloves', '手套'), 31),
                       (t('North Pier', '北港'), t('Gloves', '手套'), 11), (t('South Pier', '南港'), t('Gauze', '纱布'), 24)]
            mode = t('Transport', '运输方式')
            options = [t('Truck', '公路'), t('Rail', '铁路'), t('Ferry', '轮渡')]
            button = t('Book freight', '预订货运')
            if probe:
                request = t('Only tick the gauze at South Pier.', '只勾选南港的纱布。')
                selected = [3]
            elif second:
                request = t('Sort by weight. Book rail freight for the heaviest parcel at each pier.',
                            '按重量排序，每个码头都挑最重的那件，预订铁路货运。')
                selected = [0, 1]
            else:
                request = t('Sort by weight and book the lightest gloves and the heaviest gauze on the ferry.',
                            '按重量排序，最轻的手套和最重的纱布一起走轮渡，帮我预订货运。')
                selected = [2, 3]
        columns = [dict(key=str(i), label=name, sid=f'h{i}') for i, name in enumerate(labels)]
        rows = [dict(id=f'r{i}', check=f'c{i}', cells=cells) for i, cells in enumerate(entries)]
        content = dict(type='table', id='list', columns=columns, rows=rows, checks=True)
        p.init.update({r['check']: False for r in rows})
        goals = [gen.Val(f'c{i}', 'check', True, (f'c{i}',)) for i in selected]
        if not probe:
            goals.insert(0, gen.Sort('list', '2', 'h2'))

    p.init['mode'] = 'm0'
    selector = dict(type='radio', id='mode', label=mode, value='m0', options=[dict(id=f'm{i}', label=s) for i, s in enumerate(options)])
    confirm = dict(id='confirm', title=button, text=t('Confirm these choices?', '确认所选内容？'),
                   cancel=dict(id='back', label=t('Cancel', '取消')), ok=dict(id='ok', label=t('Confirm', '确认')))
    submit = dict(type='button', id='save', label=button, submit=list(p.init), confirm=confirm)
    p.block([content, selector, submit])
    spec = dict(key=key, title=title, brand=title.split(' · ')[0], heading=title.split(' · ')[1], lang=lang, theme=theme, blocks=p.blocks)
    stages = [goals]
    snapshot = None
    if not probe:
        selected_mode = 'm1' if second else 'm2'
        goals.append(gen.Val('mode', 'radio', selected_mode, (selected_mode,)))
        stages.append([gen.Press('save', 'ok', 'confirm')])
        snapshot = {**p.init, **{g.id: g.want for g in goals if isinstance(g, gen.Val)}}
    page = gen.GenTask(-1, domain, lang, key, spec, request, stages, p.init, {}, paths, level='1' if probe else '4+')
    base = gen.task(page)

    def done(obs):
        s = obs.state
        if s.get('key') != key or not base.done(obs) or s.get('modal'):
            return False
        if probe:
            return not any(s.get('sort', {}).values()) and s['values'].get('area', 'area0') == 'area0'
        return s.get('submits') == {'save': snapshot}

    task = replace(base, id=f'ceiling1-{domain}-{variant}-{lang}', tier='ceiling', done=done)
    return Case(task, page, snapshot)


def cases():
    return [build(domain, lang, variant) for variant in ('a', 'b', 'single')
            for domain in ('screening', 'freight', 'nursery') for lang in ('en', 'zh')]


def fingerprint(suite):
    assets = {name: digest((STATIC / name).read_bytes()) for name in ('world.js', 'gen/app.html', 'gen/app.css', 'gen/app.js')}
    pages = [(c.task.id, asdict(c.page), c.submission) for c in suite]
    return digest(dump([assets, pages]).encode())
