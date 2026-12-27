import argparse
from collections import Counter
from pathlib import Path

from . import __doc__ as about
from .bar import Icons
from .lists import check, make, table, without_number


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m moved_icons", description=about, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("what", choices=["move", "check"])
    parser.add_argument("list", type=Path)
    parser.add_argument("new_list", type=Path)
    parser.add_argument("--icons", type=Path, required=True)
    parser.add_argument("--fills", type=Path)
    parser.add_argument("--pool", type=Path, nargs="*", default=[], metavar="OTHER_LIST")
    parser.add_argument("--workers", type=int, default=8)
    args = parser.parse_args()
    icons = Icons(args.icons)
    if args.what == "move":
        notes = make(args.list, args.new_list, icons, args.fills, args.pool, args.workers)
        print(table(notes))
        print(f"{sum(note.get('pictures', 0) for note in notes)} new pictures, {sum(note.get('bytes', 0) for note in notes) / 1e9:.1f} GB")
        return
    notes, wrong = check(args.list, args.new_list, icons, args.workers)
    print(table(notes))
    print(f"{len(notes)} sessions compared, {len(wrong)} with something wrong")
    for problem, number in Counter(without_number(problem) for problems in wrong.values() for problem in dict.fromkeys(problems)).most_common():
        print(f"{number:>6}  {problem}")
    for name, problems in list(wrong.items())[:20]:
        print(name, problems[:4])
    raise SystemExit(bool(wrong))


if __name__ == "__main__":
    main()
