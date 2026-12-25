"""The people whose voices say the spoken requests, split by person into training and test.

    python -m voices.people

people.jsonl has one line per person: id, language, split, gender, the reference clip the voice is cloned from, the
words said in it, where it comes from and its license. The command reads the public archives (about 30 GB) without
storing them, keeps the listed clips after checking their checksums, and writes clips and list to <VOICES_HOME>.

  English   LibriTTS-R (CC BY 4.0): train-clean-100 for training, dev-clean and test-clean for tests.
  Mandarin  AISHELL-3 (Apache-2.0): people in its training part for training, all others for tests. Nobody under 14.

A person never changes split and is never taken off the list, so a voice heard in training cannot return in a test.
New people go at the end. refs/README.md says what these voices may be used for.
"""

import hashlib
import json
import sys
import tarfile
import urllib.request
from functools import lru_cache
from pathlib import Path

from .bank import VoiceSpec, home

LIST = Path(__file__).with_name("people.jsonl")
SPLITS = ("train", "test")
CORPORA = {
    "libritts": {"name": "LibriTTS-R", "version": "OpenSLR 141", "license": "CC-BY-4.0"},
    "aishell3": {"name": "AISHELL-3", "version": "13ba8ea6d75d7e8cc3565f5bb2f6345f26fb2b93", "license": "Apache-2.0"},
}


@lru_cache(maxsize=1)
def people() -> tuple[dict, ...]:
    return tuple(json.loads(line) for line in LIST.read_text(encoding="utf-8").splitlines())


def voices(lang: str, split: str) -> list[VoiceSpec]:
    return [
        VoiceSpec(p["id"], "qwen3tts", lang, p["accent"], p["gender"], p["age"], params={"mode": "clone", "ref": str(home() / p["ref"]), "ref_text": p["text"]}, source=p["source"])
        for p in people()
        if p["lang"] == lang and p["split"] == split
    ]


def source(person: str) -> dict:
    return CORPORA[person.split("-")[0]] | {"item": person}


def fetch(out: Path) -> int:
    """Writes the reference clips that are missing under `out`; returns how many."""
    missing: dict[str, dict[str, dict]] = {}
    for person in people():
        path = out / person["ref"]
        if not path.exists() or _sha256(path.read_bytes()) != person["sha256"]:
            missing.setdefault(person["source"], {})[person["member"]] = person
    count = sum(map(len, missing.values()))
    for source, members in missing.items():
        with urllib.request.urlopen(source, timeout=60) as response, tarfile.open(fileobj=response, mode="r|gz") as archive:
            for entry in archive:
                person = members.pop(entry.name, None)
                if person is None:
                    continue
                data = archive.extractfile(entry).read()
                if _sha256(data) != person["sha256"]:
                    raise ValueError(f"{entry.name} in {source} is not the clip listed for {person['id']}")
                (out / person["ref"]).parent.mkdir(parents=True, exist_ok=True)
                (out / person["ref"]).write_bytes(data)
                if not members:
                    break
        if members:
            raise ValueError(f"{source} has no {sorted(members)}")
    (out / LIST.name).write_bytes(LIST.read_bytes())
    return count


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def main() -> None:
    if len(sys.argv) > 1:
        sys.exit(__doc__)
    count = fetch(home())
    print(f"{len(people())} people, {count} clips fetched into {home() / 'people'}")


if __name__ == "__main__":
    main()
