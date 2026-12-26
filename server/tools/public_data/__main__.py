import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sd_server.native.format import Codec

from public_data import boxes, cards, counts, entered, overlap, personal, procua, recorder, sample, scaled, score, scrolled, sessions, tasks, thoughts, wording
from public_data.remote import pull, save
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
    for name, what in (("scaled", "find the AgentNet recordings whose points are off by a factor"), ("scrolled", "measure how far the screen moved in every scroll of AgentNet")):
        compared = commands.add_parser(name, help=what)
        compared.add_argument("root", type=Path)
        compared.add_argument("folder", type=Path, help="the folder with the pictures")
        compared.add_argument("--jobs", type=int, default=16)
    window = commands.add_parser("recorder", help="find the window of the program that AgentNet was recorded with")
    window.add_argument("root", type=Path)
    window.add_argument("folder", type=Path, help="the folder with the pictures")
    window.add_argument("chosen", type=Path, nargs="*", help="lists of the tasks of which every screen is looked at, and not only the last one")
    window.add_argument("--jobs", type=int, default=64, help="questions at the same time")
    enter = commands.add_parser("entered", help="find out whether the Enter behind a typed text did anything")
    enter.add_argument("root", type=Path)
    enter.add_argument("folder", type=Path, help="the folder with the pictures")
    enter.add_argument("--jobs", type=int, default=64, help="questions at the same time")
    kept = commands.add_parser("counts", help="count what is used and list what is left out")
    kept.add_argument("source", choices=("procua", "agentnet", "osatlas"))
    kept.add_argument("root", type=Path)
    for name, what in (("requests", "whose goals can be spoken as they are, for voices.speak"), ("goals", "and a language, for requests that an open model writes")):
        asked = commands.add_parser(name, help=f"pick AgentNet tasks {what}")
        asked.add_argument("root", type=Path)
        asked.add_argument("out", type=Path)
        asked.add_argument("--count", type=int, required=True)
        asked.add_argument("--without", type=Path, nargs="*", default=[], help="lists of tasks that are already used elsewhere")
        asked.add_argument("--seed", type=int, default=56)
        if name == "requests":
            asked.add_argument("--split", choices=("train", "test"), default="train", help="test requests are said by people who are not heard in training")
        else:
            asked.add_argument("--learned", type=float, default=0.7, help="the smallest share of the actions of a task that has to be learned")
    private = commands.add_parser("personal", help="leave out the tasks with personal details in the goal or the typed text")
    private.add_argument("tasks", type=Path, help="what goals wrote")
    private.add_argument("out", type=Path)
    private.add_argument("--jobs", type=int, default=64, help="questions at the same time")
    shown = commands.add_parser("screens", help="fetch the pictures of the chosen AgentNet tasks")
    shown.add_argument("root", type=Path)
    shown.add_argument("out", type=Path)
    shown.add_argument("chosen", type=Path, nargs="+", help="lists with the id of every task")
    shown.add_argument("--test-screens", type=Path, required=True, help="zip of the ScreenSpot-v2 pictures, which must not enter training")
    shown.add_argument("--jobs", type=int, default=16)
    made = commands.add_parser("sessions", help="turn AgentNet tasks into sessions once their requests are spoken and their pictures are there")
    made.add_argument("root", type=Path)
    made.add_argument("out", type=Path, help="the folder with the pictures")
    made.add_argument("chosen", type=Path, help="the list of requests")
    made.add_argument("--speech", type=Path, nargs="+", required=True, help="output folders of voices.speak")
    made.add_argument("--name", required=True, help="name of the new list")
    made.add_argument("--count", type=int, required=True)
    made.add_argument("--apart", type=Path, nargs="*", default=[], help="lists of sessions or tasks that must not share a picture with the new list")
    made.add_argument("--alike", type=float, default=1.0, help="how similar a screen of those lists may be, for example 0.95")
    made.add_argument("--longest", type=int, default=sys.maxsize, help="how many positions a session may have")
    made.add_argument("--jobs", type=int, default=16)
    made.add_argument("--thoughts", type=Path, help="write the same sessions with these thoughts")
    made.add_argument("--seed", type=int, default=56)
    thought = commands.add_parser("thoughts", help="let an open vision model write a thought before every action")
    thought.add_argument("root", type=Path)
    thought.add_argument("folder", type=Path, help="the folder with the pictures")
    thought.add_argument("out", type=Path, help="the file with the thoughts, which may already have some")
    thought.add_argument("chosen", type=Path, nargs="+", help="lists with the id of every task")
    thought.add_argument("--after", action="store_true", help="also show the screen after the action")
    thought.add_argument("--reason", type=int, default=0, help="tokens the model may spend on reasoning before it names the target")
    thought.add_argument("--jobs", type=int, default=128, help="tasks at the same time")
    worded = commands.add_parser("wording", help="let an open vision model write the requests and a second open model check them")
    worded.add_argument("root", type=Path)
    worded.add_argument("folder", type=Path, help="the folder with the pictures")
    worded.add_argument("chosen", type=Path, help="what goals wrote")
    worded.add_argument("out", type=Path, help="the requests, for voices.casual")
    worded.add_argument("--reader", required=True, help="the vLLM server with the second model")
    worded.add_argument("--jobs", type=int, default=24, help="tasks at the same time")
    for part in (window, enter, private, thought, worded):
        part.add_argument("--url", required=True, help="the vLLM server that open_model.py describes")
        part.add_argument("--priority", type=int, default=0, help="the server answers questions with a lower number first")
    for part in (made, thought):
        part.add_argument("--tokenizer", type=Path, required=True, help="tokenizer.json of the base model")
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
            folder = args.root / "images"
            for store, names in wanted.items():
                missing = {name for name in names if not (folder / name).exists()}
                pull(ARCHIVES[store], missing, lambda files: [save(folder, *file) for file in files.items()], args.jobs)
    elif args.command == "cards":
        cards.write(args.images, args.out, args.jobs)
    elif args.command == "join":
        args.out.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in score.join(args.source, args.root, args.sample, args.verdicts)))
    elif args.command == "score":
        for path in args.verdicts:
            print(path.name, *score.report(path), sep="\n  ")
    elif args.command == "overlap":
        overlap.write(args.root)
    elif args.command == "scaled":
        scaled.write(args.root, args.folder, args.jobs)
    elif args.command == "scrolled":
        scrolled.write(args.root, args.folder, args.jobs)
    elif args.command == "recorder":
        recorder.write(args.root, args.folder, args.chosen, args.url, args.priority, args.jobs)
    elif args.command == "entered":
        entered.write(args.root, args.folder, args.url, args.priority, args.jobs)
    elif args.command == "counts":
        counts.write(args.source, args.root)
    elif args.command == "requests":
        sessions.requests(args.root, args.out, args.count, args.split, args.without, args.seed)
    elif args.command == "goals":
        sessions.goals(args.root, args.out, args.count, args.without, args.learned, args.seed)
    elif args.command == "personal":
        print(json.dumps(personal.write(args.tasks, args.out, args.url, args.priority, args.jobs), indent=1))
    elif args.command == "wording":
        writer, reader = wording.asker(args.url, "qwen", args.priority), wording.asker(args.reader, "gemma")
        print(json.dumps(wording.write(args.root, args.folder, args.chosen, args.out, writer, reader, args.jobs), indent=1))
    elif args.command == "screens":
        sessions.screens(args.root, args.out, args.chosen, args.test_screens, args.jobs)
    else:
        from transformers import PreTrainedTokenizerFast

        codec = Codec(PreTrainedTokenizerFast(tokenizer_file=str(args.tokenizer)))
        if args.command == "sessions":
            made = sessions.write(args.root, args.out, args.chosen, args.speech, args.name, codec, args.count, args.apart, args.thoughts, args.seed, args.alike, args.longest, args.jobs)
            print(json.dumps(made, indent=1))
        else:
            thoughts.write(args.root, args.folder, args.chosen, args.out, args.url, codec, args.after, args.reason, args.priority, args.jobs)


if __name__ == "__main__":
    main()
