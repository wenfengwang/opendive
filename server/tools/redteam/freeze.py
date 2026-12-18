"""The freezer entry point `redteam_judge` calls: `freeze_case(episode_dir, case_id, dest_dir)` writes `dest_dir/case.json` and the
audio, with `dest_dir` named after the case id (`<set>/cases/<case_id>`)."""

from pathlib import Path

from .modes import freeze


def freeze_case(episode: Path, case_id: str, dest: Path) -> None:
    dest = Path(dest)
    if dest.name != case_id:
        raise ValueError(f"{dest} is not named after {case_id}")
    freeze(Path(episode), dest.parent, case_id)
