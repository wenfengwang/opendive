import hashlib
import io
import tarfile

import pytest

from voices import people


def test_people_are_split_once_and_for_all():
    rows = people.people()
    assert len({p["id"] for p in rows}) == len(rows)
    assert all(people.source(p["id"])["license"] == p["license"] for p in rows)
    for lang in ("en", "zh"):
        test = people.voices(lang, "test")
        assert len(test) >= 20 and {v.gender for v in test} == {"female", "male"}
        assert not {v.id for v in test} & {v.id for v in people.voices(lang, "train")}
    first = people.LIST.read_bytes().splitlines(keepends=True)[:467]
    assert hashlib.sha256(b"".join(first)).hexdigest() == "b04b5a570ec8db993717908f0420a0691afc57f141a7f223ed16f77c63a0e671"


def test_fetch_keeps_only_listed_clips_that_match_their_checksum(tmp_path, monkeypatch):
    archive = tmp_path / "corpus.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        for name in ("a.wav", "b.wav", "c.wav"):
            info = tarfile.TarInfo(name)
            info.size = 5
            tar.addfile(info, io.BytesIO(name.encode()))

    def person(name, content):
        return {"id": name, "ref": f"people/{name}", "source": archive.as_uri(), "member": name, "sha256": hashlib.sha256(content).hexdigest()}

    out = tmp_path / "home"
    monkeypatch.setattr(people, "people", lambda: (person("b.wav", b"b.wav"),))
    assert people.fetch(out) == 1 and people.fetch(out) == 0
    assert [p.name for p in (out / "people").iterdir()] == ["b.wav"]
    monkeypatch.setattr(people, "people", lambda: (person("c.wav", b"other"),))
    with pytest.raises(ValueError, match="not the clip listed"):
        people.fetch(out)
    monkeypatch.setattr(people, "people", lambda: (person("d.wav", b"d.wav"),))
    with pytest.raises(ValueError, match="has no"):
        people.fetch(out)
