import json
import os
import random
import re
from itertools import product
from pathlib import Path

import pytest
from PIL import Image

from sd_server import eventlog
from sd_server.native.encoder import cut, enlarged
from sd_server.native.format import (
    CONTROLS, IGNORE, Click, Codec, Drag, History, Hover, Press, Reply, Result, ScreenTimer, Scroll, Settings, Status,
    TypeText, Unit, Writer, action_from_json, action_to_json, to_commands, to_grid, to_pixel, to_result,
)

DESIGN = Path(__file__).parents[2] / "docs" / "design"
SPEC = DESIGN / "model-format.md"
MODEL = os.environ.get("SD_MINICPM_MODEL")
SCREEN = (("overview",), ("left", "right"))
SUCCEEDED, INTERRUPTED, SKIPPED = Result("succeeded"), Result("interrupted", "cancelled"), Result("skipped", "cancelled")
STOP, FINISH = Status("interrupt"), Status("finish")


class ByteTokenizer:
    """One token per byte, plus the control tokens."""

    added_tokens_decoder = dict(enumerate((*CONTROLS, "<|tts_pad|>"), 256))

    def encode(self, text, *, add_special_tokens):
        names = {token: i for i, token in self.added_tokens_decoder.items()}
        pieces = re.split("(" + "|".join(map(re.escape, names)) + ")", text)
        return [i for p in pieces for i in ([names[p]] if p in names else p.encode())]

    def decode(self, ids, *, skip_special_tokens, clean_up_tokenization_spaces):
        parts = [self.added_tokens_decoder[i].encode() if i > 255 else bytes([i]) for i in ids]
        return b"".join(parts).decode(errors="replace")


EXAMPLES = {
    "Listening and waiting": [
        (Unit(views=SCREEN), Reply()),
        (Unit(), Reply()),
        (Unit(views=SCREEN), Reply()),
    ],
    "Speaking while acting": [
        (Unit(views=SCREEN), Reply(action=Click((912, 48)), speech="Sure, opening")),
        (Unit(views=SCREEN, result=SUCCEEDED), Reply(action=Click((120, 310)), speech=" Settings for you.", speech_ends=True)),
        (Unit(views=SCREEN, result=SUCCEEDED), Reply()),
    ],
    "The user changes their mind before the action has run": [
        (Unit(views=SCREEN), Reply(action=Click((310, 420)))),
        (Unit(), Reply(action=STOP)),
        (Unit(result=SKIPPED), Reply(action=Click((310, 465)), speech="Okay, April.", speech_ends=True)),
        (Unit(views=SCREEN, result=SUCCEEDED), Reply()),
    ],
    "The user says stop": [
        (Unit(views=SCREEN), Reply(action=TypeText("Thank you for coming on Monday."))),
        (Unit(views=SCREEN), Reply(action=STOP, speech="Stopping.", speech_ends=True)),
        (Unit(views=SCREEN, result=INTERRUPTED), Reply()),
        (Unit(), Reply()),
    ],
    "A task in several steps": [
        (Unit(views=SCREEN), Reply("The search box is at the top.", Click((480, 90)), "Looking for trains.", True)),
        (Unit(views=SCREEN, result=SUCCEEDED), Reply(action=TypeText("trains to Oslo"))),
        (Unit(views=SCREEN, result=SUCCEEDED), Reply(action=Press("enter"))),
        (Unit(result=SUCCEEDED), Reply()),
        (Unit(views=SCREEN), Reply(action=FINISH, speech="Here are the trains.", speech_ends=True)),
    ],
    "A result arrives late": [
        (Unit(views=SCREEN), Reply(action=Press("ctrl+s"))),
        (Unit(), Reply()),
        (Unit(), Reply(speech="Not yet, I'm still waiting.", speech_ends=True)),
        (Unit(views=SCREEN, result=SUCCEEDED), Reply(action=FINISH, speech="It's saved now.", speech_ends=True)),
    ],
}


@pytest.fixture
def codec():
    return Codec(ByteTokenizer(), Settings(max_output=400, max_speech=100))


def history(codec):
    return History(codec, codec.prefix("Help the user."))


def write(codec, units):
    session = history(codec)
    for unit, reply in units:
        session.observe(unit)
        session.answer(reply)
    return session


@pytest.mark.parametrize("title", EXAMPLES)
def test_spec_example_is_what_the_code_writes(codec, title):
    section = SPEC.read_text().split(f"### {title}\n", 1)[1]
    block = re.search(r"```text\n(.*?)```", section, re.S)[1]
    lines = [line for line in block.splitlines() if not line.startswith("#")]
    session = history(codec)
    assert lines == [codec.show((*session.observe(unit), *session.answer(reply))) for unit, reply in EXAMPLES[title]]


@pytest.mark.parametrize("title", EXAMPLES)
def test_serving_builds_the_training_sequence(codec, title):
    trained = write(codec, EXAMPLES[title])
    session = history(codec)
    fed = [token for span in session.spans for token in span.ids]
    for unit, reply in EXAMPLES[title]:
        fed += [token for span in session.observe(unit) for token in span.ids]
        output = [token for span in codec.encode_reply(reply) for token in span.ids]
        added = session.generated(output)
        assert codec.read_reply(added[:-1]) == reply
        fed += output + list(added[-1].ids)
    assert tuple(fed) == session.ids == trained.ids
    assert session.spans == trained.spans


def test_only_what_the_model_writes_is_trained(codec):
    session = write(codec, EXAMPLES["A task in several steps"])
    written = [codec.show([s]) for s in session.spans if s.part in ("listen", "think", "action", "speech", "end")]
    trained = codec.text([label for label in session.labels if label != IGNORE])
    assert trained == "".join(written)
    assert "<|listen|>" in trained and "[screen]" not in trained and "<tool_response>" not in trained
    assert all(label in (IGNORE, token) for token, label in zip(session.ids, session.labels, strict=True))


def test_an_answer_that_is_not_learned_stays_in_the_history(codec):
    units = EXAMPLES["A task in several steps"]
    session = history(codec)
    for k, (unit, reply) in enumerate(units):
        session.observe(unit)
        start = len(session.ids)
        session.answer(reply, learn=k != 1)
        assert (set(session.labels[start:]) == {IGNORE}) == (k == 1)
    assert session.ids == write(codec, units).ids


def test_future_input_never_changes_earlier_tokens(codec):
    units = [step for example in EXAMPLES.values() for step in example]
    full = write(codec, units).ids
    for k in range(1, len(units)):
        past = write(codec, units[:k]).ids
        other = write(codec, [*units[:k], (Unit(views=SCREEN[:1]), Reply(speech="Something else."))]).ids
        assert full[:len(past)] == other[:len(past)] == past
        assert full[len(past):] != other[len(past):]


def test_history_keeps_the_spelling_the_model_used(codec):
    long = '<tool_call>{"CLICK": {"point": [500, 400], "button": "left", "count": 1}}</tool_call><|chunk_eos|>'
    session = history(codec)
    session.observe(Unit())
    assert codec.show(session.generated(codec._ids(long))) == long + "</unit>"
    assert session.action == "open"


def test_one_action_is_open_at_a_time(codec):
    session = history(codec)
    with pytest.raises(ValueError, match="result needs an open action"):
        session.observe(Unit(result=SUCCEEDED))
    session.observe(Unit())
    with pytest.raises(ValueError, match="no action to interrupt"):
        session.answer(Reply(action=STOP))
    session.answer(Reply(action=TypeText("hello")))
    for reply in (Reply(action=Click((1, 2))), Reply(action=FINISH)):
        session.observe(Unit())
        with pytest.raises(ValueError, match="no result yet"):
            session.answer(reply)
        session.answer(Reply(speech="Typing."))
    session.observe(Unit())
    session.answer(Reply(action=STOP))
    session.observe(Unit())
    with pytest.raises(ValueError, match="no action to interrupt"):
        session.answer(Reply(action=STOP))
    session.answer(Reply())
    session.observe(Unit(result=INTERRUPTED))
    session.answer(Reply(action=FINISH))
    session.observe(Unit())
    session.answer(Reply(action=Click((1, 2))))


def pick(session, output, send=lambda action: True, unit=Unit(), **options):
    """What the program makes of a model that picks these tokens one after the other."""
    codec, writer = session.codec, Writer(session, send, **options)
    session.observe(unit)
    for token in codec._ids(output):
        if not writer.done:
            writer.add(token)
    assert writer.done
    session.generated(writer.ids)
    return codec.text(writer.ids), writer.problem


@pytest.mark.parametrize("title", EXAMPLES)
def test_a_proper_output_is_kept_as_it_is(codec, title):
    session, sent = history(codec), []
    for unit, reply in EXAMPLES[title]:
        output = codec.show(codec.encode_reply(reply))
        assert pick(session, output, lambda action: sent.append(action) or True, unit) == (output, None)
    assert session.spans == write(codec, EXAMPLES[title]).spans
    assert sent == [reply.action for _, reply in EXAMPLES[title] if reply.action]


@pytest.mark.parametrize("output, kept", [
    ("<|chunk_eos|>", "<|listen|>"),
    ("hello", "<|listen|>"),
    ("<think>a</think>hello", "<think>a</think><|listen|>"),
    ("<think>a</think><think>b", "<think>a</think><|listen|>"),
    ("<think>a<tool_call>", "<think>a</think><|listen|>"),
    ("<think>a<|chunk_eos|>", "<think>a</think><|listen|>"),
    ("<think></think><|speak|>a<|chunk_eos|>", "<|speak|>a<|chunk_eos|>"),
    ("<|speak|><|turn_eos|>", "<|listen|>"),
    ("<|speak|>a<|listen|>", "<|speak|>a<|chunk_eos|>"),
    ('<tool_call>{"CLICK":[1,2]}</tool_call><|listen|>', '<tool_call>{"CLICK":[1,2]}</tool_call><|chunk_eos|>'),
    ('<tool_call>{"CLICK":[1,2]}</tool_call><|speak|><|chunk_eos|>', '<tool_call>{"CLICK":[1,2]}</tool_call><|chunk_eos|>'),
    ('<think>a</think><tool_call>{"CLICK":[1,2]}<|chunk_eos|>', "<think>a</think><|listen|>"),
    ("<tool_call></tool_call>", "<|listen|>"),
    ('<tool_call>{"CLICK":[1,2]</tool_call>', "<|listen|>"),
    ('<tool_call>{"CLICK":[1,2000]}</tool_call>', "<|listen|>"),
    ('<tool_call>{"STATUS":"interrupt"}</tool_call>', "<|listen|>"),
])
def test_what_does_not_fit_is_taken_out(codec, output, kept):
    text, problem = pick(history(codec), output)
    assert text == kept
    assert (problem is None) == (output in ("<think></think><|speak|>a<|chunk_eos|>", "<|speak|><|turn_eos|>", '<tool_call>{"CLICK":[1,2]}</tool_call><|speak|><|chunk_eos|>'))


def test_an_action_without_an_end_is_cut_off_and_the_thought_stays():
    codec, sent = Codec(ByteTokenizer(), Settings()), []
    session = history(codec)
    text, problem = pick(session, "<think>Type it.</think><tool_call>" + '{"TYPE":"' + "x" * 200, sent.append)
    assert text == "<think>Type it.</think><|listen|>"
    assert problem == "the action is not complete" and sent == [] and session.action == "none"


@pytest.mark.parametrize("output, kept", [
    ("<think>" + "a" * 100, "<think>" + "a" * 45 + "</think><|listen|>"),
    ("<|speak|>" + "b" * 100, "<|speak|>" + "b" * 18 + "<|chunk_eos|>"),
    ("<think>" + "a" * 40 + "</think><|speak|>" + "b" * 100, "<think>" + "a" * 40 + "</think><|speak|>bbbb<|chunk_eos|>"),
    ("<think>" + "a" * 44 + "</think><|speak|>", "<think>" + "a" * 44 + "</think><|listen|>"),
    ('<tool_call>{"TYPE":"' + "x" * 34 + '"}</tool_call>', '<tool_call>{"TYPE":"' + "x" * 34 + '"}</tool_call><|chunk_eos|>'),
    ('<tool_call>{"TYPE":"' + "x" * 20 + '"}</tool_call><|speak|>' + "b" * 100, '<tool_call>{"TYPE":"' + "x" * 20 + '"}</tool_call><|speak|>' + "b" * 13 + "<|chunk_eos|>"),
])
def test_a_thought_and_speech_end_where_the_unit_is_full(output, kept):
    assert pick(history(Codec(ByteTokenizer(), Settings())), output) == (kept, None)


def test_the_writer_keeps_exactly_what_the_grammar_allows():
    codec = Codec(ByteTokenizer(), Settings())
    kept = []
    for thought, action, speech, ends in product(range(47), (None, Click((1, 2)), TypeText("x" * 30)), (0, 1, 2, 17, 18, 19), (False, True)):
        if ends > speech:
            continue
        reply = Reply("a" * thought, action, "b" * speech, ends)
        parts = [f"<think>{reply.thought}</think>" * bool(thought), f"<tool_call>{json.dumps(action_to_json(action), separators=(',', ':'))}</tool_call>" if action else "",
                 f"<|speak|>{reply.speech}{'<|turn_eos|>' * ends}" * bool(speech), "<|chunk_eos|>" if action or speech else "<|listen|>"]
        try:
            codec.encode_reply(reply)
        except ValueError:
            assert pick(history(codec), "".join(parts))[0] != "".join(parts)
        else:
            kept.append(len(codec._ids("".join(parts))))
            assert pick(history(codec), "".join(parts)) == ("".join(parts), None)
    assert max(kept) == codec.settings.max_output == 48


def test_the_model_can_go_on_listening_after_anything(codec):
    session = history(codec)
    for output in ("<think>Not for me.</think><|listen|>", '<tool_call>{"CLICK":[1,2]}</tool_call><|chunk_eos|>', "<|listen|>",
                   "<|speak|>I will<|chunk_eos|>", "<|listen|>", "<think>Still talking.</think><|listen|>"):
        assert pick(session, output) == (output, None)


def test_an_action_that_cannot_leave_is_taken_out(codec):
    session = history(codec)
    click = '<tool_call>{"CLICK":[1,2]}</tool_call>'
    assert pick(session, click + "<|chunk_eos|>", lambda action: False) == ("<|listen|>", "the action was not sent")
    assert pick(session, click + "<|chunk_eos|>") == (click + "<|chunk_eos|>", None)
    assert pick(session, click + "<|chunk_eos|>") == ("<|listen|>", "the last action has no result yet")


@pytest.mark.parametrize("text", ["(a)\n(b)", "f(x) = [1, 2]\r\n\t{y}", "第一行\n（第二行）", "caf\u00e9 \U0001f600)"])
def test_line_breaks_and_parentheses_can_be_written(codec, text):
    reply = Reply(thought=text, action=TypeText(text), speech=text, speech_ends=True)
    output = codec.text([token for span in codec.encode_reply(reply) for token in span.ids])
    sent = []
    assert pick(history(codec), output, lambda action: sent.append(action) or True) == (output, None)
    assert sent == [TypeText(text)]


def test_whatever_the_model_picks_the_output_fits():
    codec = Codec(ByteTokenizer(), Settings(max_output=24, max_speech=4))
    click = codec._ids('<tool_call>{"CLICK":[1,2]}</tool_call>')
    pieces = [*([i] for i in codec.controls), *([i] for i in b"ab(\n\xff"), *[click, list(b"some words ")] * 6, *([codec._id[token]] for token in CONTROLS[8:16] * 6)]
    chance = random.Random(0)
    session, problems, longest, sent = history(codec), set(), 0, 0
    for _ in range(4000):
        session.observe(Unit(result=SUCCEEDED if session.action != "none" and chance.random() < 0.5 else None))
        writer, picked = Writer(session, lambda action: chance.random() < 0.8), 0
        while not writer.done:
            for token in chance.choice(pieces):
                if not writer.done:
                    writer.add(token)
                    picked += 1
        sent += any(span.part == "action" for span in session.generated(writer.ids))
        problems.add(writer.problem)
        longest = max(longest, picked, len(writer.ids))
        del session.spans[1:]
    assert longest == codec.settings.max_output
    assert {None, "the action is not complete", "the action was not sent", "a token that does not belong there"} < problems
    assert sent > 100


@pytest.mark.parametrize("action, spelling", [
    (Click((500, 400)), '{"CLICK":[500,400]}'),
    (Click((0, 1000), "right"), '{"CLICK":{"point":[0,1000],"button":"right"}}'),
    (Click((5, 6), count=2), '{"CLICK":{"point":[5,6],"count":2}}'),
    (Hover((520, 180)), '{"HOVER":[520,180]}'),
    (Drag((300, 400), (700, 400)), '{"DRAG":{"from":[300,400],"to":[700,400]}}'),
    (Drag((1, 2), (3, 4), "middle"), '{"DRAG":{"from":[1,2],"to":[3,4],"button":"middle"}}'),
    (Scroll("y", -3), '{"SCROLL":{"axis":"y","delta":-3}}'),
    (TypeText('He said "hi"\n你好'), '{"TYPE":"He said \\"hi\\"\\n你好"}'),
    (Press("ctrl+shift+t"), '{"PRESS":"ctrl+shift+t"}'),
    (Press("cmd"), '{"PRESS":"cmd"}'),
    (STOP, '{"STATUS":"interrupt"}'),
])
def test_action_spelling(codec, action, spelling):
    span = next(s for s in codec.encode_reply(Reply(action=action)) if s.part == "action")
    assert codec.show([span]) == f"<tool_call>{spelling}</tool_call>"
    assert codec.read_action(span) == action
    assert action_from_json(json.loads(json.dumps(action_to_json(action)))) == action


@pytest.mark.parametrize("value", [
    [], {}, {"CLICK": [1, 2], "TYPE": "a"}, {"click": [1, 2]}, {"CLICK": [1]}, {"CLICK": [1, 2, 3]}, {"CLICK": [1.0, 2]},
    {"CLICK": [True, 2]}, {"CLICK": [-1, 2]}, {"CLICK": [1, 1001]}, {"CLICK": {"point": [1, 2], "button": "up"}},
    {"CLICK": {"point": [1, 2], "count": 4}}, {"CLICK": {"point": [1, 2], "speed": 1}}, {"DRAG": {"from": [1, 2]}},
    {"SCROLL": {"axis": "y", "delta": 0}}, {"SCROLL": {"axis": "z", "delta": 1}}, {"TYPE": ""}, {"TYPE": 5},
    {"PRESS": "shift+ctrl+a"}, {"PRESS": "ctrl+ctrl"}, {"PRESS": "ctrl+"}, {"PRESS": "a+b"}, {"PRESS": "A"},
    {"STATUS": "continue"}, {"WAIT": 500},
])
def test_invalid_actions_are_refused(value):
    with pytest.raises(ValueError):
        action_from_json(value)


@pytest.mark.parametrize("spelling", [
    '{"CLICK":[1,2],"CLICK":[3,4],"CLICK":[5,6]}', '{"CLICK":[1,2],"CLICK":[1,2]}', '{"DRAG":{"from":[1,2],"from":[3,4],"to":[5,6]}}',
    '{"CLICK":{"point":[1,2],"count":1,"count":2}}', '{"TYPE":"a","TYPE":"b"}',
])
def test_an_action_with_a_key_written_twice_is_never_sent(codec, spelling):
    sent = []
    output = f"<tool_call>{spelling}</tool_call><|chunk_eos|>"
    assert pick(history(codec), output, sent.append) == ("<|listen|>", "a key is written twice")
    assert sent == []
    with pytest.raises(ValueError, match="written twice"):
        codec.read_reply(codec.split(codec._ids(output)))


@pytest.mark.parametrize("output", [
    "", "hello", "<|chunk_eos|>", "<|listen|><|chunk_eos|>", "<|listen|>hello", "<|speak|>hello", "<|speak|><|chunk_eos|>",
    "<|speak|>a<|turn_eos|>b<|chunk_eos|>", "<|speak|>a<|listen|><|chunk_eos|>", "<|speak|>a<|speak|>b<|chunk_eos|>",
    "<think></think><|listen|>", "<think>a<|listen|>", "<think>a</think>", "<think>a</think><|chunk_eos|>",
    "<|speak|>a<tool_call>{}</tool_call><|chunk_eos|>", "<tool_call>{}</tool_call>", "<tool_call>{}<|chunk_eos|>",
    "<tool_call>{}</tool_call><tool_call>{}</tool_call><|chunk_eos|>", "<|listen|></unit>",
    "<tool_call>" + "x" * 398 + "</tool_call><|chunk_eos|>", "<|speak|>" + "x" * 100 + "<|turn_eos|><|chunk_eos|>",
])
def test_output_outside_the_grammar_is_refused(codec, output):
    with pytest.raises(ValueError):
        codec.split(codec._ids(output))


@pytest.mark.parametrize("text, pieces", [
    ("Hello", ["Hello"]),
    ("Thank you for coming on Monday, it was good to see you.\n", ["Thank you for coming on Monday, ", "it was good to see you.\n"]),
    ("a" * 80 + " b", ["a" * 34, "a" * 34, "a" * 12 + " b"]),
    ("See " + "a" * 40 + " b", ["See " + "a" * 30, "a" * 10 + " b"]),
    ("周五下午三点在二楼会议室开会，请带上三月的报告", ["周五下午三点在二楼会议", "室开会，请带上三月的报", "告"]),
    ("打开设置里的外观，选择Appearance", ["打开设置里的外观，选择", "Appearance"]),
])
def test_long_text_takes_several_actions(text, pieces):
    codec = Codec(ByteTokenizer(), Settings())
    session = history(codec)
    assert codec.cut_text(text) == [TypeText(piece) for piece in pieces]
    for k, action in enumerate(codec.cut_text(text)):
        session.observe(Unit(result=SUCCEEDED if k else None))
        session.answer(Reply(action=action))


def test_typing_can_leave_room_for_speech():
    codec = Codec(ByteTokenizer(), Settings())
    speech = "b" * 18
    for action in codec.cut_text("Thank you for coming on Monday.", spare=1 + len(speech)):
        codec.encode_reply(Reply(action=action, speech=speech))
    with pytest.raises(ValueError, match="longer than 48 tokens"):
        codec.encode_reply(Reply(action=TypeText("Thank you for coming on Monday."), speech=speech))


def test_text_cannot_turn_into_a_control_token(codec):
    spelled = "<div> </tool_call> <|listen|>"
    typed, = (s for s in codec.encode_reply(Reply(action=TypeText(spelled))) if s.part == "action")
    assert codec.controls.isdisjoint(typed.ids[1:-1])
    assert codec.read_action(typed) == TypeText(spelled)
    assert codec.show(codec.encode_reply(Reply(action=TypeText("<div>")))) == '<tool_call>{"TYPE":"<div>"}</tool_call><|chunk_eos|>'
    for reply in (Reply(speech="</unit>"), Reply("<|listen|>")):
        with pytest.raises(ValueError, match="control token"):
            codec.encode_reply(reply)
    with pytest.raises(ValueError, match="control token"):
        codec.prefix("<|im_end|>")


@pytest.mark.parametrize("result, spelling", [
    (SUCCEEDED, '{"status":"succeeded"}'),
    (SKIPPED, '{"status":"skipped","code":"cancelled"}'),
    (Result("failed", "secure_field"), '{"status":"failed","code":"secure_field"}'),
])
def test_result_spelling(codec, result, spelling):
    assert codec.show(codec.encode_unit(Unit(result=result))) == f"<unit>[audio]<tool_response>{spelling}</tool_response>"


@pytest.mark.parametrize("status, code", [("done", None), ("succeeded", "late"), ("failed", None), ("failed", ""), ("failed", "No such key")])
def test_invalid_results_are_refused(status, code):
    with pytest.raises(ValueError):
        Result(status, code)


def screen(columns, rows):
    return (("overview",), *[("tile",) * columns] * rows)


def test_unit_sizes(codec):
    size = lambda spans: sum(len(s.ids) for s in spans)
    assert size(codec.encode_unit(Unit())) == 11
    assert size(codec.encode_unit(Unit(views=screen(4, 2)))) == 606
    assert len(write(codec, [(Unit(), Reply())]).ids) - len(history(codec).ids) == 13
    voice = codec.prefix("Hi.", voice="recording", voice_positions=30)
    assert codec.show(voice) == "<|im_start|>system\nHi.\n<|audio_start|>[audio]<|audio_end|><|im_end|>"
    assert len(voice[1].ids) == 30 and voice[1].payload == "recording"
    with pytest.raises(ValueError, match="too many views"):
        codec.encode_unit(Unit(views=screen(3, 3)))


@pytest.mark.parametrize("columns, rows, tiles", [(0, 0, ""), (3, 2, "TTT\nTTT"), (4, 2, "TTTT\nTTTT"), (2, 3, "TT\nTT\nTT")])
def test_each_row_of_tiles_is_a_line(codec, columns, rows, tiles):
    view = "<unk>" * 64
    _, shown, _ = codec.encode_unit(Unit(views=screen(columns, rows)))
    assert codec.text(shown.ids) == f"<image>{view}</image>" + tiles.replace("T", f"<slice>{view}</slice>")
    assert shown.payload == ("overview", *["tile"] * columns * rows)


def test_the_overview_has_a_row_of_its_own(codec):
    with pytest.raises(ValueError, match="overview alone"):
        codec.encode_unit(Unit(views=(("overview", "left", "right"),)))


@pytest.mark.gpu
@pytest.mark.skipif(not MODEL, reason="SD_MINICPM_MODEL is not set")
@pytest.mark.parametrize("size, rows", [
    ((1280, 720), [1, 3, 3]),
    ((1920, 1080), [1, 4, 4]),
    ((720, 1280), [1, 2, 2, 2]),
    ((1080, 1920), [1, 2, 2, 2, 2]),
    ((960, 540), [1, 4, 4]),
    ((440, 440), [1]),
])
def test_a_screen_has_the_tokens_of_the_official_program(tmp_path, size, rows):
    from transformers import AutoProcessor

    processor = AutoProcessor.from_pretrained(MODEL, trust_remote_code=True)
    Image.new("RGB", size).save(tmp_path / "screen.png")
    views = cut(tmp_path / "screen.png", processor.image_processor, 9)
    _, shown, _ = Codec(processor.tokenizer).encode_unit(Unit(views=views))
    size = enlarged(size, processor.image_processor, 8)
    official = processor.image_processor.get_slice_image_placeholder(size, max_slice_nums=8, use_image_id=False)
    assert shown.ids == tuple(processor.tokenizer.encode(official, add_special_tokens=False))
    assert [len(row) for row in views] == rows


def seen(spans):
    return [(span.part, span.ids, span.payload) for span in spans]


def test_a_full_context_loses_its_old_screens_and_nothing_else():
    codec = Codec(ByteTokenizer(), Settings(context=2400, drop_screens_before=1500))
    session = history(codec)
    session.observe(Unit("remember this", SCREEN))
    session.answer(Reply(action=Click((1, 2))))
    session.observe(Unit("a", SCREEN, SUCCEEDED))
    session.answer(Reply(speech="Done."))
    while session.fits(Unit("b", SCREEN)):
        session.observe(Unit("b", SCREEN))
        session.answer(Reply())
    with pytest.raises(ValueError, match="context is full"):
        session.observe(Unit("b", SCREEN))
    before = session.spans
    starts = [sum(len(span.ids) for span in before[:k]) for k in range(len(before))]
    session.shorten()
    assert seen(session.spans) == seen(span for span, start in zip(before, starts) if span.part != "screen" or start >= 1500)
    assert sum(span.part == "screen" for span in before) > sum(span.part == "screen" for span in session.spans) >= 3
    assert set(session.labels) == {IGNORE}
    added = (*session.observe(Unit("b", SCREEN)), *session.answer(Reply(speech="Yes.")))
    assert codec.text([label for label in session.labels if label != IGNORE]) == "<|speak|>Yes.<|chunk_eos|>"
    assert tuple(session.spans[-len(added):]) == added


def test_the_shortened_history_is_known_long_before_it_is_needed():
    codec = Codec(ByteTokenizer(), Settings(context=4000, drop_screens_before=2000))
    session, ahead = history(codec), []
    while session.fits(Unit(views=SCREEN)):
        if len(session.ids) >= 2000:
            ahead.append(session.without_old_screens())
        session.observe(Unit(views=SCREEN))
        session.answer(Reply())
    session.shorten()
    assert len(ahead) >= 5 and all(seen(session.spans[:len(spans)]) == seen(spans) for spans in ahead)


def test_a_context_that_is_full_of_sound_is_refused():
    session = history(Codec(ByteTokenizer(), Settings(context=400, drop_screens_before=200)))
    with pytest.raises(ValueError, match="context is full"):
        for k in range(100):
            unit = Unit(views=SCREEN if k == 0 else ())
            if not session.fits(unit):
                session.shorten()
            session.observe(unit)
            assert len(session.ids) + session.codec.settings.max_output + 1 <= 400
            session.answer(Reply())


def test_settings_are_stored_with_a_checkpoint(tmp_path):
    settings = Settings(max_views=1, max_output=40)
    settings.save(tmp_path)
    assert Settings.load(tmp_path) == settings != Settings()


def test_units_and_time():
    assert [Settings().unit_at(s) for s in (0, 0.999, 1.0, 59.9)] == [0, 0, 1, 59]
    fine = Settings(unit_seconds=0.2)
    assert fine.audio_positions == 2
    assert [fine.unit_at(k * 0.2) for k in range(500)] == list(range(500))
    assert [fine.unit_at(k * 0.2 + 0.199) for k in range(500)] == list(range(500))
    for seconds in (0, 0.25, 0.05):
        with pytest.raises(ValueError):
            Settings(unit_seconds=seconds)


def test_screen_is_sent_on_change_and_on_a_timer():
    timer = ScreenTimer(Settings(refresh_seconds=3))
    assert [timer.due(k, screen) for k, screen in enumerate("aaabbbbbcaaaa")] == [
        True, False, False, True, False, False, True, False, True, True, False, False, True]


@pytest.mark.parametrize("size", [1001, 1080, 1280, 1920, 3840])
def test_grid_values_survive_the_trip_to_pixels(size):
    for value in range(1001):
        pixel = to_pixel(value, size)
        assert 0 <= pixel < size
        assert to_grid(pixel + 0.5, size) == value
    assert (to_grid(0, size), to_grid(size, size)) == (0, 1000)


@pytest.mark.parametrize("action, commands", [
    (Click((500, 1000)), [{"type": "computer.click", "at": [640, 719], "button": "left"}]),
    (Click((0, 0), "right", 2), [{"type": "computer.click", "at": [0, 0], "button": "right", "count": 2}]),
    (Hover((500, 500)), [{"type": "computer.move", "x": {"absolute": 640}, "y": {"absolute": 360}}]),
    (Drag((0, 0), (500, 500)), [
        {"type": "computer.drag", "button": "left", "x": {"absolute": 0}, "y": {"absolute": 0}},
        {"type": "computer.move", "x": {"absolute": 640}, "y": {"absolute": 360}},
        {"type": "computer.release"}]),
    (Scroll("y", -3), [{"type": "computer.scroll", "dx": 0, "dy": 150}]),
    (Scroll("x", 2), [{"type": "computer.scroll", "dx": 100, "dy": 0}]),
    (TypeText("hi\n"), [{"type": "computer.text", "text": "hi\n"}]),
    (Press("enter"), [{"type": "computer.press", "key": "enter"}]),
    (Press("ctrl+shift+t"), [{"type": "computer.hotkey", "keys": ["ctrl", "shift", "t"]}]),
    (STOP, []),
    (FINISH, []),
])
def test_commands_for_the_desktop(action, commands):
    assert to_commands(action, (1280, 720)) == commands


@pytest.mark.parametrize("results, one", [
    ([SUCCEEDED], SUCCEEDED),
    ([SKIPPED], SKIPPED),
    ([SUCCEEDED, SUCCEEDED, SUCCEEDED], SUCCEEDED),
    ([SKIPPED, SKIPPED, SUCCEEDED], SKIPPED),
    ([SUCCEEDED, SKIPPED, SUCCEEDED], INTERRUPTED),
    ([SUCCEEDED, SUCCEEDED, Result("failed", "input_error")], Result("interrupted", "input_error")),
])
def test_an_action_has_one_result(results, one):
    assert to_result(results) == one


def action_from_log(command):
    match command:
        case {"type": "computer.click", "at": [x, y]}:
            return Click((to_grid(x + 0.5, 1280), to_grid(y + 0.5, 720)))
        case {"type": "computer.text", "text": text}:
            return TypeText(text)
        case {"type": "computer.press", "key": key}:
            return Press(key)
        case {"type": "computer.hotkey", "keys": keys}:
            return Press("+".join(keys))


@pytest.mark.parametrize("log", sorted((DESIGN / "event-log").glob("*.jsonl")), ids=lambda path: path.stem)
def test_an_event_log_can_be_written_in_this_format(codec, log):
    episode = eventlog.load(log)
    by_step = {(e["event"], e["step"]): e for e in episode.events if "step" in e}
    actions = episode.actions()
    session = history(codec)
    for k, step in enumerate(episode.all("model.step")):
        assert step["audio"] == [k, k + 1]
        results = [actions[name]["finished"] for name in step.get("results", ())]
        assert len(results) <= 1 and all(codec.settings.unit_at(actions[name]["result"]["t"]) <= k for name in step.get("results", ()))
        requested, cancel, speech = (by_step.get((event, step["id"])) for event in ("action.requested", "cancel.requested", "model.speech"))
        action = action_from_log(requested["command"]) if requested else STOP if cancel else None
        if requested:
            assert to_commands(action, (1280, 720)) == [requested["command"]]
        session.observe(Unit(step["audio"], SCREEN if "screens" in step else (), Result(results[0]["status"], results[0].get("code")) if results else None))
        added = session.answer(Reply(action=action, speech=speech["text"] if speech else "", speech_ends=bool(speech)))
        assert (added[0].part == "listen") == (not requested and not cancel and not speech)
