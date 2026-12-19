"""Detached shutdown guard for an explicitly assigned, dedicated staging VM only."""

import argparse
import os
import subprocess
import time
import urllib.request
from pathlib import Path

WATCH = "native-data-watch.service"
JOB = "native-data-job.service"
TIMER = "native-data-deadline.timer"
IDLE = 1200


def metadata(field):
    url = "http://169.254.169.254/computeMetadata/v1/" + field
    request = urllib.request.Request(url, headers={"Metadata-Flavor": "Google"})
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=3) as f:
        if f.headers.get("Metadata-Flavor") != "Google":
            raise RuntimeError("invalid metadata reply")
        return f.read().decode().strip()


def check_machine(project, instance):
    if not all(value and value.strip() for value in (project, instance)):
        raise ValueError("expected project and instance are required")
    if metadata("project/project-id") != project or metadata("instance/name") != instance:
        raise RuntimeError("not the assigned staging instance")


def active(unit):
    return subprocess.run(["systemctl", "is-active", "--quiet", unit], timeout=10).returncode == 0


def gpu_busy():
    if not Path("/dev/nvidiactl").exists():
        return False
    try:
        output = subprocess.check_output(["nvidia-smi", "--query-gpu=utilization.gpu", "--format=csv,noheader,nounits"], text=True, timeout=10)
        return any(int(line) > 0 for line in output.splitlines())
    except (OSError, ValueError, subprocess.SubprocessError):
        return False


def watch(project, instance):
    check_machine(project, instance)
    subprocess.run(["systemd-notify", "--ready"], check=True)
    last = time.monotonic()
    while True:
        busy = active(JOB) or gpu_busy()
        now = time.monotonic()
        if busy:
            last = now
        elif now - last >= IDLE:
            subprocess.run(["sudo", "-n", "/sbin/shutdown", "-h", "now"], check=True)
            return
        time.sleep(15)


def arm(project, instance, deadline):
    check_machine(project, instance)
    remaining = deadline - int(time.time())
    if not 0 < remaining <= 86400:
        raise ValueError("deadline must be in the next 24 hours")
    if any(active(unit) for unit in (TIMER, WATCH, JOB)):
        raise RuntimeError("dedicated guard or job already active")
    subprocess.run(["sudo", "-n", "systemd-run", "--unit=native-data-deadline", f"--on-active={remaining}s", "--timer-property=AccuracySec=1s",
                    "/sbin/shutdown", "-h", "now"], check=True)
    subprocess.run(["sudo", "-n", "systemd-run", f"--unit={WATCH}", f"--uid={os.getuid()}", "--property=Restart=on-failure", "--property=RestartSec=5s",
                    "--property=Type=notify", "--property=NotifyAccess=all", "/usr/bin/python3", "-I", str(Path(__file__).resolve()),
                    "--project", project, "--instance", instance, "watch"], check=True)
    if not active(TIMER) or not active(WATCH):
        raise RuntimeError("shutdown guard inactive")


def run(project, instance, command):
    check_machine(project, instance)
    if not command or not Path(command[0]).is_absolute() or not active(TIMER) or not active(WATCH):
        raise RuntimeError("need armed shutdown guard and an absolute executable path")
    subprocess.run(["sudo", "-n", "systemd-run", f"--unit={JOB}", "--collect", "--wait", f"--uid={os.getuid()}", "--same-dir",
                    "--setenv=OMP_NUM_THREADS=1", "--setenv=OPENBLAS_NUM_THREADS=1", "--setenv=MKL_NUM_THREADS=1",
                    "--setenv=TOKENIZERS_PARALLELISM=false", f"--setenv=HOME={Path.home()}", *command], check=True)


def main(argv=None):
    p = argparse.ArgumentParser(allow_abbrev=False)
    p.add_argument("--project", required=True)
    p.add_argument("--instance", required=True)
    p.add_argument("action", choices=("arm", "watch", "run"))
    p.add_argument("args", nargs=argparse.REMAINDER)
    args = p.parse_args(argv)
    if args.action == "arm":
        deadline, = args.args
        arm(args.project, args.instance, int(deadline))
    elif args.action == "watch":
        watch(args.project, args.instance)
    else:
        run(args.project, args.instance, args.args)


if __name__ == "__main__":
    main()
