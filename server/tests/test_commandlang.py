import pytest

from sd_server.model.commandlang import CommandParser, FrameRef
from swift_port import action_is_supported, drawing_is_valid

F1 = FrameRef(1000, 1000, 500)
F2 = FrameRef(2000, 1000, 500)


def run(*chunks: str, frames=None) -> tuple[CommandParser, list[dict]]:
    parser = CommandParser()
    out = []
    for i, chunk in enumerate(chunks):
        out += parser.feed(chunk, (frames or [F1] * len(chunks))[i])
    return parser, out


def ready(updates):
    return [u["command"] for u in updates if u["op"] == "ready"]


def test_click_scales_grid_to_frame_pixels():
    _, out = run("click 500,500\n")
    assert out == [{"op": "ready", "command_id": "cmd_1", "input_video_capture_ntp_ms": 1000,
                    "command": {"type": "computer.click", "button": "left", "at": [500, 250]}}]


@pytest.mark.parametrize("line,command", [
    ("double 100,200", {"type": "computer.click", "button": "left", "count": 2, "at": [100, 100]}),
    ("rclick 0,1000", {"type": "computer.click", "button": "right", "at": [0, 500]}),
    ("move 1000,0", {"type": "computer.move", "x": {"absolute": 1000}, "y": {"absolute": 0}}),
    ("scroll 300", {"type": "computer.scroll", "dy": 300, "dx": 0}),
    ("scroll -200,40", {"type": "computer.scroll", "dy": -200, "dx": 40}),
    ("press Return", {"type": "computer.press", "key": "enter"}),
    ("hotkey cmd+c", {"type": "computer.hotkey", "keys": ["cmd", "c"]}),
    ("wait 250", {"type": "computer.sleep", "ms": 250.0}),
    ("finish", {"type": "computer.finish"}),
    ("CLICK 1,2", {"type": "computer.click", "button": "left", "at": [1, 1]}),
])
def test_plain_verbs(line, command):
    _, out = run(line + "\n")
    assert ready(out) == [command]
    assert action_is_supported(command)


@pytest.mark.parametrize("line", ["click 860,8 20", "click 860, 820", "click  860 , 820 ", "click 8 60,820"])
def test_spaces_inside_the_coordinate_pair_are_ignored(line):
    _, out = run(line + "\n", frames=[FrameRef(1, 1000, 1000)])
    assert ready(out)[0]["at"] == [860, 820]


def test_two_numbers_without_a_comma_are_not_a_point():
    parser, out = run("click 500 300\n")
    assert out == [] and parser.rejected == ["click 500 300"]


def test_coordinates_clamp_to_the_picture():
    _, out = run("click 1500,-20\n")
    assert ready(out)[0]["at"] == [1000, 0]


def test_a_line_is_held_until_its_newline_and_may_span_chunks():
    parser, out = run("cli", "ck 10", ",20")
    assert out == []
    out = parser.feed("\n", F1)
    assert ready(out)[0]["at"] == [10, 10]


def test_finish_line_completes_an_unterminated_command():
    parser, _ = run("click 10,20")
    assert ready(parser.finish_line())[0]["at"] == [10, 10]


def test_typed_text_streams_begin_delta_ready():
    _, out = run('type "hel', 'lo wor', 'ld"\n')
    assert [u["op"] for u in out] == ["begin", "delta", "delta", "delta", "ready"]
    assert out[0] == {"op": "begin", "command_id": "cmd_1", "command_type": "computer.text", "begins_typing": True,
                      "input_video_capture_ntp_ms": 1000}
    assert "".join(u["append"] for u in out if u["op"] == "delta") == "hello world"
    assert all(u["field"] == "text" for u in out if u["op"] == "delta")
    assert out[-1]["command"] == {"type": "computer.text", "text": "hello world"}


def test_typed_text_unescapes_and_ignores_what_follows_the_closing_quote():
    _, out = run('type "a\\"b\\nc" trailing\nfinish\n')
    assert ready(out)[0] == {"type": "computer.text", "text": 'a"b\nc'}
    assert ready(out)[1] == {"type": "computer.finish"}


def test_escape_split_across_chunks():
    _, out = run('type "a\\', '"b"\n')
    assert ready(out)[0]["text"] == 'a"b'


def test_unquoted_text_runs_to_the_end_of_the_line():
    _, out = run("type hello there\nclick 1,1\n")
    assert ready(out)[0]["text"] == "hello there"
    assert len(ready(out)) == 2


def test_say_becomes_a_label_the_client_accepts():
    _, out = run('say "Clicking the blue button"\n')
    command = ready(out)[0]
    assert command["type"] == "computer.label" and command["id"] == "status"
    assert command["at"] == [20, 20] and command["text"] == "Clicking the blue button"
    assert drawing_is_valid(command)


def test_updates_use_the_frame_of_the_unit_where_the_verb_appeared():
    parser, out = run('type "he', 'llo"\n', "click 5,5\n", frames=[F1, F2, F2])
    assert {u["input_video_capture_ntp_ms"] for u in out if u["command_id"] == "cmd_1"} == {1000}
    assert {u["input_video_capture_ntp_ms"] for u in out if u["command_id"] == "cmd_2"} == {2000}


def test_a_plain_command_spanning_units_keeps_the_frame_of_its_verb():
    parser = CommandParser()
    assert parser.feed("click 5", F1) == []
    out = parser.feed(",5\n", F2)
    assert out[0]["input_video_capture_ntp_ms"] == 1000


def test_missing_capture_time_is_omitted():
    _, out = run("finish\n", frames=[FrameRef(None, 10, 10)])
    assert "input_video_capture_ntp_ms" not in out[0]


@pytest.mark.parametrize("line", [
    "Sure, I will click the button", "click 500 300", "click 1", "scroll down", "press", "hotkey cmd+", "wait soon",
    "finish now", "drag 1,1", "",
])
def test_unparseable_lines_are_rejected_and_produce_nothing(line):
    parser, out = run(line + "\n")
    assert out == []
    assert parser.rejected == ([line] if line else [])


def test_ids_continue_across_commands_and_text():
    _, out = run('click 1,1\ntype "a"\nclick 2,2\n')
    assert [u["command_id"] for u in out if u["op"] in ("ready",)] == ["cmd_1", "cmd_2", "cmd_3"]


def test_cancel_withdraws_an_open_text_command_and_drops_a_partial_line():
    parser, out = run('type "he')
    cancelled = parser.cancel()
    assert cancelled == [{"op": "cancelled", "command_id": "cmd_1", "command": {"type": "computer.text"},
                          "input_video_capture_ntp_ms": 1000}]
    assert parser.feed("llo\"\nclick 3,3\n", F1)[0]["command"]["at"] == [3, 2]
    parser.feed("click 9", F1)
    assert parser.cancel() == []
    assert parser.finish_line() == []


def grounds(updates):
    return [u for u in updates if u["op"] == "ground"]


@pytest.mark.parametrize("line,target,command", [
    ('click "the blue Submit button"', "the blue Submit button", {"type": "computer.click", "button": "left"}),
    ('double "the file icon"', "the file icon", {"type": "computer.click", "button": "left", "count": 2}),
    ('rclick "the desktop"', "the desktop", {"type": "computer.click", "button": "right"}),
    ('move "the OK button"', "the OK button", {"type": "computer.move"}),
    ("click the Cancel button", "the Cancel button", {"type": "computer.click", "button": "left"}),
    ("click 提交按钮", "提交按钮", {"type": "computer.click", "button": "left"}),
])
def test_a_point_verb_with_a_description_asks_to_be_grounded(line, target, command):
    parser, out = run(line + "\n")
    assert out == [{"op": "ground", "command_id": "cmd_1", "input_video_capture_ntp_ms": 1000, "target": target, "command": command}]
    assert parser.rejected == []


def test_the_closing_quote_of_a_description_ends_the_line_without_a_newline():
    _, out = run('click "the Submit', ' button"')
    assert [u["target"] for u in grounds(out)] == ["the Submit button"]


def test_an_opening_quote_alone_does_not_end_the_line():
    _, out = run('click "', 'x"')
    assert [u["target"] for u in grounds(out)] == ["x"]


def test_a_description_keeps_the_frame_of_the_unit_where_the_verb_began():
    _, out = run('click "the Sub', 'mit button"\n', frames=[F1, F2])
    assert grounds(out)[0]["input_video_capture_ntp_ms"] == 1000


def test_numbers_still_make_a_direct_click_and_descriptions_mix_with_other_commands():
    _, out = run('click 500,500\nclick "the OK button"\npress enter\n')
    assert [u["op"] for u in out] == ["ready", "ground", "ready"]
    assert [u["command_id"] for u in out] == ["cmd_1", "cmd_2", "cmd_3"]


def test_place_puts_a_position_into_a_grounded_command():
    from sd_server.model.commandlang import place

    assert place({"type": "computer.click", "button": "left", "count": 2}, 10.4, 20.6) == {"type": "computer.click", "button": "left", "count": 2, "at": [10, 21]}
    assert place({"type": "computer.move"}, 5.0, 6.0) == {"type": "computer.move", "x": {"absolute": 5}, "y": {"absolute": 6}}


def test_an_empty_description_is_rejected():
    parser, out = run('click ""\n')
    assert out == [] and parser.rejected == ['click ""']


@pytest.mark.parametrize("line,number,command", [
    ("click #12", 12, {"type": "computer.click", "button": "left"}),
    ("click # 3", 3, {"type": "computer.click", "button": "left"}),
    ("double #4", 4, {"type": "computer.click", "button": "left", "count": 2}),
    ("rclick #5", 5, {"type": "computer.click", "button": "right"}),
    ("move #6", 6, {"type": "computer.move"}),
])
def test_a_point_verb_with_an_element_number_asks_to_be_picked(line, number, command):
    parser, out = run(line + "\n")
    assert out == [{"op": "pick", "command_id": "cmd_1", "input_video_capture_ntp_ms": 1000, "element": number, "command": command}]
    assert parser.rejected == []


def test_a_number_that_straddles_two_chunks_is_one_element():
    _, out = run("click #1", "2\n")
    assert [u["element"] for u in out] == [12]
