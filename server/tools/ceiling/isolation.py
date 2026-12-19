"""Fail-closed checks inside an already isolated Linux worker; this is not a sandbox launcher."""

import os
import re
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from closed_loop import desktop
from native_data.episode import require


def status(process):
    return dict(line.split(':', 1) for line in (process / 'status').read_text().splitlines() if ':' in line)


def worker():
    require(sys.flags.isolated and os.geteuid() != 0, 'need non-root isolated Python')
    proc = Path('/proc/self')
    st = status(proc)
    require(int(st['NoNewPrivs']) == 1 and not any(int(st[k], 16) for k in ('CapEff', 'CapPrm', 'CapBnd', 'CapAmb')), 'worker privileges')
    for name in ('net', 'mnt'):
        parent = os.environ.get('PARENT_' + name.upper(), '')
        require(re.fullmatch(rf'{name}:\[[0-9]+\]', parent) and os.readlink(proc / 'ns' / name) != parent, 'need separate worker namespaces')
    require({name for _, name in socket.if_nameindex()} == {'lo'}, 'only loopback allowed')
    for family in ('-4', '-6'):
        require(not subprocess.check_output(['ip', family, 'route', 'show', 'default'], timeout=3).strip(), 'unexpected route')
    mounts = (proc / 'mountinfo').read_text().splitlines()
    fs = {row.split()[4]: row.split(' - ')[1].split()[0] for row in mounts}
    require(all(fs.get(k) == 'tmpfs' for k in ('/', '/tmp', '/dev/shm')) and not any(' shared:' in x for x in mounts), 'need private ephemeral filesystem')
    require(not any(Path(p).exists() for p in ('/home', '/root', '/run/user', '/tmp/.X11-unix')) and not any(Path('/tmp').glob('.X*-lock')),
            'host files or existing desktop visible')
    require(not any(os.environ.get(k) for k in ('DISPLAY', 'WAYLAND_DISPLAY', 'XAUTHORITY', 'SSH_AUTH_SOCK', 'DBUS_SESSION_BUS_ADDRESS')),
            'unexpected host session')
    require(Path.home().resolve().is_relative_to('/tmp') and Path(tempfile.gettempdir()).resolve() == Path('/tmp'), 'need private temporary home')
    require(desktop.CHROME and Path(desktop.CHROME).is_absolute() and os.statvfs(desktop.CHROME).f_flag & os.ST_RDONLY,
            'need read-only browser launcher')


async def local_ice():
    from ipaddress import ip_address
    from aioice import Connection

    connection = Connection(ice_controlling=True, stun_server=None, turn_server=None)
    try:
        await connection.gather_candidates()
        candidates = connection.local_candidates
        require(candidates, 'live blocked: no isolated host ICE candidate')
        for candidate in candidates:
            address = ip_address(candidate.host)
            require(candidate.type == 'host' and candidate.transport.lower() == 'udp' and candidate.port > 0
                    and address.is_private and not (address.is_unspecified or address.is_multicast or address.is_link_local or address.is_loopback),
                    'live blocked: unexpected ICE candidate')
        return len(candidates)
    finally:
        await connection.close()


def renderer(process, parent):
    argv = (process / 'cmdline').read_bytes().split(b'\0')
    if b'--type=renderer' not in argv:
        return None
    st = status(process)
    depth, filters = len(st['NSpid'].split()), int(st['Seccomp_filters'])
    require(not any(a.startswith((b'--no-sandbox', b'--disable-seccomp', b'--disable-namespace-sandbox')) for a in argv)
            and int(st['NoNewPrivs']) == 1 and int(st['Seccomp']) == 2 and filters > int(parent['Seccomp_filters'])
            and not int(st['CapEff'], 16) and depth >= len(parent['NSpid'].split()) + 2, 'renderer sandbox not verified')
    return dict(pid_depth=depth, seccomp_filters=filters)


def verify_browser(pid):
    parent = status(Path('/proc/self'))
    found, pending = [], [Path('/proc') / str(pid)]
    while pending:
        process = pending.pop()
        try:
            if proof := renderer(process, parent):
                found.append(proof)
            for child_list in (process / 'task').glob('*/children'):
                pending.extend(Path('/proc') / child for child in child_list.read_text().split())
        except (FileNotFoundError, ProcessLookupError):
            continue
    return found


class Desktop(desktop.Desktop):
    def start(self):
        super().start()
        require(self._procs['xvfb'].poll() is None and Path(f'/tmp/.X11-unix/X{self.number}').is_socket(), 'private Xvfb failed')

    def launch_chrome(self, url):
        require(re.fullmatch(r'http://127\.0\.0\.1:[0-9]+/static/gen/app\.html\?s=[0-9a-f]{16}&lang=(en|zh)', url), 'unexpected page')
        flags = [arg for arg in desktop.CHROME_FLAGS if arg != '--no-sandbox']
        require(not any('sandbox' in arg or 'seccomp' in arg for arg in flags), 'unexpected browser flags')
        profile = tempfile.mkdtemp(dir=self._tmp)
        proc = self._procs['chrome'] = subprocess.Popen(
            [desktop.CHROME, f'--user-data-dir={profile}', *flags, url], env=self.env,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        for _ in range(100):
            require(proc.poll() is None, 'sandboxed browser exited')
            self.protection = verify_browser(proc.pid)
            if self.protection:
                return
            time.sleep(.1)
        raise RuntimeError('no protected renderer under browser launcher')
