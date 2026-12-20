"""Runs a condition across several virtual desktops in parallel.

    python -m closed_loop.run --cond live --out DIR --clips CLIPS --workers 6 --reps 5 [worker options]

Every option the worker knows is passed through. Re-running the same command resumes.
"""

import argparse
import subprocess
import sys


def main() -> None:
    p = argparse.ArgumentParser(allow_abbrev=False)
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--display-base", type=int, default=100)
    args, rest = p.parse_known_args()
    procs = [subprocess.Popen([sys.executable, "-u", "-m", "closed_loop.worker", "--display", str(args.display_base + i), "--shard", str(i), "--shards", str(args.workers), *rest])
             for i in range(args.workers)]
    codes = [proc.wait() for proc in procs]
    sys.exit(max(codes))


if __name__ == "__main__":
    main()
