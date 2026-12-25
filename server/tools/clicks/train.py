"""Trains on click sessions in another layout.

    PYTHONPATH=tools:src python -m clicks.train LAYOUT TRAIN.jsonl OUT [options of sd_server.native.train]
"""

import argparse

from sd_server.native import train

from . import layouts


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m clicks.train", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("layout", choices=layouts.LAYOUTS)
    args, rest = parser.parse_known_args()
    train.main(rest, write=getattr(layouts, args.layout))


if __name__ == "__main__":
    main()
