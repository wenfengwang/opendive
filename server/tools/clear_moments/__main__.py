"""Marks requests, and shows the marks to people."""

import argparse
import json
import sys
import time
from pathlib import Path

from clear_moments.marks import Server, mark_all, shown


def rows(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def main():
    parser = argparse.ArgumentParser(prog="clear_moments", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    mark = commands.add_parser("mark", help="requests that are already in OUT are passed over")
    mark.add_argument("requests", type=Path)
    mark.add_argument("out", type=Path)
    mark.add_argument("--server", required=True, help="such as http://127.0.0.1:8000")
    mark.add_argument("--parallel", type=int, default=64)
    mark.add_argument("--priority", type=int, default=0)
    show = commands.add_parser("show")
    show.add_argument("requests", type=Path)
    show.add_argument("marks", type=Path)
    args = parser.parse_args()
    requests = rows(args.requests)
    if args.command == "show":
        found = {row["id"]: row["steps"] for row in rows(args.marks) if "steps" in row}
        for number, request in enumerate((request for request in requests if request["id"] in found), 1):
            print(f"{number}. {request['id']}\n{shown(request, found[request['id']])}\n")
        return
    done = {row["id"] for row in rows(args.out)} if args.out.exists() else set()
    left, began, failed = [request for request in requests if request["id"] not in done], time.time(), 0
    with args.out.open("a", encoding="utf-8", buffering=1) as sink:
        for count, row in enumerate(mark_all(left, Server(args.server, args.priority), args.parallel), 1):
            failed += "error" in row
            sink.write(json.dumps(row, ensure_ascii=False) + "\n")
            if count % 50 == 0 or count == len(left):
                print(f"{count}/{len(left)} after {time.time() - began:.0f} s, {failed} without an answer", file=sys.stderr, flush=True)


if __name__ == "__main__":
    main()
