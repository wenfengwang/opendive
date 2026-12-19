from pathlib import Path
from types import SimpleNamespace

import pytest

from ceiling import __main__ as entry
from ceiling import isolation
from ceiling.cases import cases


def test_host_not_accepted_as_isolated(monkeypatch):
    monkeypatch.setattr(isolation, 'sys', SimpleNamespace(flags=SimpleNamespace(isolated=0)))
    with pytest.raises(ValueError, match='isolated Python'):
        isolation.worker()


def test_worker_rejects_network_before_desktop(monkeypatch):
    monkeypatch.setattr(isolation, 'sys', SimpleNamespace(flags=SimpleNamespace(isolated=1)))
    env = {'PARENT_NET': 'net:[1]', 'PARENT_MNT': 'mnt:[2]'}
    monkeypatch.setattr(isolation, 'os', SimpleNamespace(geteuid=lambda: 1000, environ=env, readlink=lambda p: p.name + ':[3]'))
    monkeypatch.setattr(isolation, 'status', lambda _: dict(NoNewPrivs='1', CapEff='0', CapPrm='0', CapBnd='0', CapAmb='0'))
    monkeypatch.setattr(isolation, 'socket', SimpleNamespace(if_nameindex=lambda: [(1, 'lo'), (2, 'eth0')]))
    with pytest.raises(ValueError, match='loopback'):
        isolation.worker()
    env['PARENT_NET'] = 'net:[3]'
    with pytest.raises(ValueError, match='namespaces'):
        isolation.worker()


@pytest.mark.parametrize('address', [None, '8.8.8.8', '127.0.0.1', '::1', '0.0.0.0', '192.0.2.1'])
async def test_live_needs_usable_host_candidate(monkeypatch, address):
    closed = []

    class Connection:
        def __init__(self, **options):
            assert options == dict(ice_controlling=True, stun_server=None, turn_server=None)

        async def gather_candidates(self):
            self.local_candidates = [SimpleNamespace(host=address, type='host', transport='udp', port=1234)] if address else []

        async def close(self):
            closed.append(True)

    monkeypatch.setattr('aioice.Connection', Connection)
    if address == '192.0.2.1':
        assert await isolation.local_ice() == 1
    else:
        with pytest.raises(ValueError, match='live blocked'):
            await isolation.local_ice()
    assert closed == [True]


def test_renderer_proof(tmp_path):
    parent = dict(NSpid='10', Seccomp_filters='1')
    base = dict(NSpid='25 12 5', Seccomp_filters='2', NoNewPrivs='1', CapEff='0', Seccomp='2')
    for change in [dict(Seccomp='0'), dict(Seccomp_filters='1'), dict(NoNewPrivs='0'), dict(CapEff='1'), dict(NSpid='25 12'), {}]:
        (tmp_path / 'cmdline').write_bytes(b'chrome\x00--type=renderer\x00')
        (tmp_path / 'status').write_text(''.join(f'{k}: {v}\n' for k, v in {**base, **change}.items()))
        if change:
            with pytest.raises(ValueError, match='sandbox'):
                isolation.renderer(tmp_path, parent)
        else:
            assert isolation.renderer(tmp_path, parent)['pid_depth'] == 3
    (tmp_path / 'cmdline').write_bytes(b'chrome\x00--type=renderer\x00--no-sandbox\x00')
    with pytest.raises(ValueError, match='sandbox'):
        isolation.renderer(tmp_path, parent)


def test_fresh_profiles_and_flags_without_chromium(monkeypatch, tmp_path):
    flags = list(isolation.desktop.CHROME_FLAGS)
    launched = []
    obj = SimpleNamespace(_tmp=tmp_path, _procs={}, env={})
    url = 'http://127.0.0.1:1234/static/gen/app.html?s=1234567890abcdef&lang=zh'

    def fake(argv, **opts):
        launched.append(argv)
        return SimpleNamespace(pid=1, poll=lambda: None)

    monkeypatch.setattr(isolation, 'subprocess', SimpleNamespace(Popen=fake, DEVNULL=-3))
    monkeypatch.setattr(isolation, 'verify_browser', lambda _: [{'pid_depth': 3}])
    for _ in range(2):
        isolation.Desktop.launch_chrome(obj, url)
    assert flags == isolation.desktop.CHROME_FLAGS and '--no-sandbox' in flags
    assert all('--no-sandbox' not in args and args[-1] == url for args in launched)
    assert launched[0][1] != launched[1][1]
    assert all(not list(Path(args[1].split('=', 1)[1]).iterdir()) for args in launched)
    monkeypatch.setattr(isolation, 'verify_browser', lambda _: [])
    monkeypatch.setattr(isolation, 'time', SimpleNamespace(sleep=lambda _: None))
    with pytest.raises(RuntimeError, match='no protected renderer'):
        isolation.Desktop.launch_chrome(obj, url)
    with pytest.raises(ValueError, match='unexpected page'):
        isolation.Desktop.launch_chrome(obj, 'https://example.org')


async def test_model_never_loaded_when_preflight_fails(monkeypatch, tmp_path):
    events = []

    class FakeDesktop:
        def __init__(self, number):
            pass

        def start(self):
            events.append('start')

        def stop(self):
            events.append('stop')

    class FakeContext:
        def __init__(self, d, clips):
            self.server = object()

        async def start(self):
            pass

        async def stop(self):
            events.append('closed')

    def reject(*args):
        raise ValueError('unprotected renderer')

    monkeypatch.setenv('SD_VERSION', 'test')
    async def no_ice():
        events.append('ice')
        raise ValueError('live blocked')

    monkeypatch.setattr(isolation, 'worker', lambda: events.append('checked'))
    monkeypatch.setattr(isolation, 'local_ice', no_ice)
    monkeypatch.setattr(isolation, 'Desktop', FakeDesktop)
    monkeypatch.setattr('closed_loop.session.Context', FakeContext)
    monkeypatch.setattr(entry, 'Desk', reject)
    monkeypatch.setattr(entry, 'adapter', lambda *_: pytest.fail('model before preflight'))
    for arm in ('text', 'audio', 'preflight'):
        args = SimpleNamespace(arm=arm, adapter='model', out=tmp_path / arm, display=5)
        with pytest.raises(ValueError, match='unprotected'):
            await entry.run(args, cases(), {}, {})
        assert events == ['checked', 'start', 'closed', 'stop']
        events.clear()
    with pytest.raises(ValueError, match='live blocked'):
        await entry.run(SimpleNamespace(arm='live'), cases(), {}, {})
    assert events == ['checked', 'ice']
