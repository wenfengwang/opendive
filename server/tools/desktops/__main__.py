import sys

from .desktop import build

if sys.argv[1:] != ["build"]:
    raise SystemExit("usage: python -m desktops build")
build()
