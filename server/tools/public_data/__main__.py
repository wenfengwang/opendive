import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from public_data import boxes, cards, counts, overlap, procua, sample, score, tasks
from public_data.remote import pull
from public_data.sources import ARCHIVES


def main() -> None:
    parser = argparse.ArgumentParser(prog="public_data")
    commands = parser.add_subparsers(dest="command", required=True)
    scan = commands.add_parser("scan", help="stream the ProCUA-SFT shards and keep the text and the image hashes")
    scan.add_argument("root", type=Path)
    scan.add_argument("--shards", type=int, nargs="*", default=range(procua.SHARDS))
    scan.add_argument("--jobs", type=int, default=16)
    read = commands.add_parser("tasks", help="turn the downloaded records into plain tasks")
    read.add_argument("source", choices=("procua", "agentnet"))
    read.add_argument("root", type=Path)
    read.add_argument("--jobs", type=int, default=16)
    drawn = commands.add_parser("sample", help="draw the steps and tasks, or the boxes, to judge")
    drawn.add_argument("source", choices=("procua", "agentnet", "osatlas"))
    drawn.add_argument("root", type=Path)
    drawn.add_argument("out", type=Path)
    drawn.add_argument("--seed", type=int, default=56)
    drawn.add_argument("--first", type=Path, help="folder of the first sample: draw again from what the filters keep, without anything seen there")
    fetch = commands.add_parser("fetch", help="download only the images that the drawn items need")
    fetch.add_argument("source", choices=("procua", "agentnet", "osatlas"))
    fetch.add_argument("root", type=Path)
    fetch.add_argument("out", type=Path)
    fetch.add_argument("--jobs", type=int, default=16)
    show = commands.add_parser("cards", help="draw one picture per step and task, with the text to read next to it")
    show.add_argument("images", type=Path)
    show.add_argument("out", type=Path)
    show.add_argument("--jobs", type=int, default=16)
    joined = commands.add_parser("join", help="add to each verdict what was judged, without any text of the dataset")
    joined.add_argument("source", choices=("procua", "agentnet", "osatlas"))
    joined.add_argument("root", type=Path)
    joined.add_argument("sample", type=Path)
    joined.add_argument("verdicts", type=Path)
    joined.add_argument("out", type=Path)
    rates = commands.add_parser("score", help="print the error rates of joined verdicts")
    rates.add_argument("verdicts", type=Path, nargs="+")
    near = commands.add_parser("overlap", help="compare the goals of AgentNet with the OSWorld tasks (needs torch and transformers)")
    near.add_argument("root", type=Path)
    kept = commands.add_parser("counts", help="count what is used and list what is left out")
    kept.add_argument("source", choices=("procua", "agentnet", "osatlas"))
    kept.add_argument("root", type=Path)
    args = parser.parse_args()
    if args.command == "scan":
        procua.scan(args.root, args.shards, args.jobs)
    elif args.command == "tasks":
        tasks.procua(args.root, args.jobs) if args.source == "procua" else tasks.agentnet(args.root)
    elif args.command == "sample":
        (boxes if args.source == "osatlas" else sample).write(args.root, args.out, args.seed, args.first)
    elif args.command == "fetch":
        wanted = (boxes if args.source == "osatlas" else sample).images(args.out)
        if args.source == "procua":
            procua.collect(args.root, wanted, args.jobs)
        else:
            for store, names in wanted.items():
                pull(ARCHIVES[store], names, args.root / "images", args.jobs)
    elif args.command == "cards":
        cards.write(args.images, args.out, args.jobs)
    elif args.command == "join":
        args.out.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in score.join(args.source, args.root, args.sample, args.verdicts)))
    elif args.command == "score":
        for path in args.verdicts:
            print(path.name, *score.report(path), sep="\n  ")
    elif args.command == "overlap":
        overlap.write(args.root)
    elif args.command == "counts":
        counts.write(args.source, args.root)


if __name__ == "__main__":
    main()
