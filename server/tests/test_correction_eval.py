import json

from bench import correction_eval
from bench.s3 import stand_in_clips_f


def test_the_window_lets_a_correction_in_where_the_default_clicks_the_first_target(tmp_path):
    clips = stand_in_clips_f(tmp_path / "tones")
    correction_eval.run(tmp_path, ["base", "window1.25"], 1, clips, 4, 0.25, ["correction"])
    table = correction_eval.summary(tmp_path)
    assert table["window1.25"]["correction"]["pass"] == 2
    rows = {(r["method"], r["lang"]): r for r in map(json.loads, (tmp_path / "replay.jsonl").read_text().splitlines())}
    assert [c["hit"] for c in rows["base", "zh"]["commands"]][:1] == ["Submit"]
    corrected = rows["window1.25", "zh"]
    assert [c["type"] for c in corrected["commands"]] == ["computer.move", "computer.move", "computer.click"]
    assert [t["outcome"] for t in corrected["trace"][:2]] == ["cancelled: corrected", "committed"]
