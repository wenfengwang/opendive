"""The people whose voices say the spoken requests, split by person into training and test.

    python -m voices.people

people.jsonl has one line per person: id, language, split, gender, age if it is known, the reference clip the voice is
cloned from, the words said in it, where it comes from and its license. The command reads the public archives (about
30 GB) without storing them, keeps the listed clips after checking their checksums, and writes clips and list to
<VOICES_HOME>.

  English   LibriTTS-R (CC BY 4.0): train-clean-100 for training, dev-clean and test-clean for tests. It gives no ages.
  Mandarin  AISHELL-3 (Apache-2.0, and no commercial use without permission; refs/README.md has both statements): people
            of 26 and older, from its training part for training, all others for tests.
            The groups under 26 are never used: people from 14 to 25 may be under 18.
            Voices made by design.py (Apache-2.0) with nobody behind them, because few of these people are men. No
            archive has their clips: the command says which are missing.

Nobody changes split, so a voice heard in training cannot return in a test. New people go at the end. Somebody leaves the
list only if the voice must not be used for anything any more. refs/README.md says what the voices may be used for.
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
CLIP_RATE = 24_000
DESIGNED = "design"
CORPORA = {
    "libritts": {"name": "LibriTTS-R", "version": "OpenSLR 141", "license": "CC-BY-4.0"},
    "aishell3": {"name": "AISHELL-3", "version": "13ba8ea6d75d7e8cc3565f5bb2f6345f26fb2b93", "license": "Apache-2.0; its publisher also says: free for academic research, no commercial use without permission"},
    DESIGNED: {"name": "Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign", "version": "5ecdb67327fd37bb2e042aab12ff7391903235d3", "license": "Apache-2.0"},
}
DESIGN_URL = "https://huggingface.co/{name}/tree/{version}".format_map(CORPORA[DESIGNED])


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
    """Writes the reference clips that are missing under `out` and are in an archive; returns how many."""
    missing: dict[str, dict[str, dict]] = {}
    for person in without_clip(out):
        if person["member"]:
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


def without_clip(out: Path) -> list[dict]:
    return [p for p in people() if not (out / p["ref"]).exists() or _sha256((out / p["ref"]).read_bytes()) != p["sha256"]]


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def main() -> None:
    if len(sys.argv) > 1:
        sys.exit(__doc__)
    count = fetch(home())
    print(f"{len(people())} people, {count} clips fetched into {home() / 'people'}")
    if left := without_clip(home()):
        sys.exit(f"{len(left)} designed voices have no clip there, from {left[0]['id']} on: copy the clips from a machine that has them")


if __name__ == "__main__":
    main()
