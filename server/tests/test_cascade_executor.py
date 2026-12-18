import base64
import io
import threading
import time

import numpy as np
import pytest
from PIL import Image

from sd_server.cascade.asr import Buffered, HttpTranscriber, clean_asr_text
from sd_server.cascade.calls import Cancelled, Token
from sd_server.cascade.executor import Executor, Turn, command_line, command_lines
from sd_server.cascade.fake import FakeOpenAI, Reply
from sd_server.cascade.judge import TextJudge
from sd_server.cascade.prompt import TEXT_JUDGE_PROMPT, executor_prompt

FRAME = Image.new("RGB", (2560, 1440), "white")


@pytest.fixture
def fake():
    made = []

    def make(chat=lambda body: [], **options):
        server = FakeOpenAI(chat, **options)
        made.append(server)
        return server

    yield make
    for server in made:
        server.close()


def lines(pieces, max_lines=4, finish="stop"):
    chunks = [(piece, None) for piece in pieces]
    chunks.append(("", finish))
    return list(command_lines(chunks, max_lines))


def test_lines_come_out_whole_whatever_the_chunking():
    assert lines(["cli", "ck 1", "00,2", "00\ntype \"he", "llo\"\npre", "ss enter\n"]) == ["click 100,200\n", 'type "hello"\n', "press enter\n"]


def test_a_last_line_without_a_newline_is_kept_unless_the_token_limit_cut_it():
    assert lines(["click 1,1\nscroll 300"]) == ["click 1,1\n", "scroll 300\n"]
    assert lines(["click 1,1\ntype \"hello wor"], finish="length") == ["click 1,1\n"]
    assert lines(["click 1,1\nclick 5"], finish="length") == ["click 1,1\n"]


def test_prose_fences_and_markers_are_dropped_and_commands_kept():
    chatter = ["Sure! Here is what I'll do:\n", "```\n", "1. click 500,500\n", "- press enter\n", "```\n",
               "This will submit the form.\n", "Move on to the next field.\n", "`scroll -300`\n"]
    assert lines(chatter) == ["click 500,500\n", "press enter\n", "scroll -300\n"]


def test_points_need_coordinates_or_a_quoted_description():
    assert command_line('click "the blue Send button"') == 'click "the blue Send button"'
    assert command_line("click 10, 20") == "click 10, 20"
    assert command_line("click the blue Send button") is None
    assert command_line('click "123"') is None
    assert command_line("double 1,2") == "double 1,2"
    assert command_line("wait") is None and command_line("wait 300") == "wait 300"
    assert command_line("NONE") == "none" and command_line("none of these") is None
    assert command_line("finish") == "finish" and command_line("Hotkey CMD+C") == "hotkey CMD+C"


def test_at_most_max_lines_and_none_ends_the_answer():
    many = [f"click {i},{i}\n" for i in range(1, 7)]
    assert lines(many) == many[:4]
    assert lines(many, max_lines=2) == many[:2]
    assert lines(["none\nclick 1,1\n"]) == ["none\n"]
    assert lines(["click 1,1\nnone\nclick 2,2\n"]) == ["click 1,1\n", "none\n"]


def test_a_thinking_block_is_skipped():
    assert lines(["<think>\nI should click 3,3\n", "maybe</think>\n\nclick 4,4\n"]) == ["click 4,4\n"]
    assert lines(["<think>still thinking click 1,1\n"]) == []


def test_the_request_has_thinking_off_the_frame_the_text_and_eight_turns_of_history():
    executor = Executor("http://unused/v1", "qwen3.8")
    history = [Turn(f"request {i}", [f"Command results: cmd_{i}: succeeded"], f"click {i},{i}\n") for i in range(10)]
    body = executor.body("SYSTEM", "click send", FRAME, ["Command results: cmd_9: failed"], history)
    assert body["chat_template_kwargs"] == {"enable_thinking": False} and body["stream"] is True and body["temperature"] == 0.0
    messages = body["messages"]
    assert messages[0] == {"role": "system", "content": "SYSTEM"}
    assert len(messages) == 1 + 2 * 8 + 1
    assert messages[1]["content"] == "The user said: request 2\nCommand results: cmd_2: succeeded" and messages[2] == {"role": "assistant", "content": "click 2,2\n"}
    image, text = messages[-1]["content"]
    assert text == {"type": "text", "text": "The user said: click send\nCommand results: cmd_9: failed"}
    url = image["image_url"]["url"]
    assert url.startswith("data:image/jpeg;base64,")
    assert Image.open(io.BytesIO(base64.b64decode(url.split(",", 1)[1]))).size == (1280, 720)
    follow = executor.body("S", None, None, ["Command results: cmd_1: succeeded"], [Turn("x", [], "")])
    assert follow["messages"][-1]["content"] == [{"type": "text", "text": "Command results: cmd_1: succeeded"}]
    assert follow["messages"][2] == {"role": "assistant", "content": "none"}
    assert Executor("u", "m", extra={}).body("S", "x", None, [], []).get("chat_template_kwargs") is None


def test_the_executor_streams_each_line_as_it_arrives_and_closes_the_request_after_the_last_allowed_line(fake):
    server = fake(lambda body: ["click 1,1\n", 0.4, "click 2,2\n", "click 3,3\n", "click 4,4\n", "click 5,5\n", 0.3, "click 6,6\n"])
    executor = Executor(server.url, "m")
    marks = {}
    started = time.perf_counter()
    arrived = []
    for line in executor.stream("S", "go", None, [], [], Token(), lambda stage: marks.setdefault(stage, time.perf_counter())):
        arrived.append((line, time.perf_counter() - started))
    assert [line for line, _ in arrived] == ["click 1,1\n", "click 2,2\n", "click 3,3\n", "click 4,4\n"]
    assert arrived[0][1] < 0.3 and arrived[1][1] >= 0.4
    assert set(marks) == {"exec_started", "first_token"}
    deadline = time.time() + 2
    while not server.aborted and time.time() < deadline:
        time.sleep(0.02)
    assert server.aborted


def test_a_cancel_from_another_thread_wakes_a_waiting_stream_at_once(fake):
    server = fake(lambda body: [2.0, "click 1,1\n"])
    token = Token()
    threading.Timer(0.2, token.cancel, args=("speech resumed",)).start()
    started = time.perf_counter()
    with pytest.raises(Cancelled):
        list(Executor(server.url, "m").stream("S", "go", None, [], [], token))
    assert time.perf_counter() - started < 0.5
    assert token.reason == "speech resumed"


def test_a_server_that_does_not_answer_times_out(fake):
    server = fake(lambda body: [1.5, "click 1,1\n"])
    started = time.perf_counter()
    with pytest.raises(TimeoutError):
        list(Executor(server.url, "m", timeout=0.3).stream("S", "go", None, [], [], Token()))
    assert time.perf_counter() - started < 1.0


def test_a_cancelled_token_never_connects(fake):
    server = fake(lambda body: ["click 1,1\n"])
    token = Token()
    token.cancel("reset")
    with pytest.raises(Cancelled):
        list(Executor(server.url, "m").stream("S", "go", None, [], [], token))
    assert server.requests == []


def test_the_text_judge_reads_one_word_about_the_transcript(fake):
    answers = {"please click the": "unfinished", "please click the send button": "complete"}
    server = fake(lambda body: [answers[body["messages"][1]["content"]]])
    judge = TextJudge(server.url, "m")
    assert judge("please click the", np.zeros(1), Token()) is False
    assert judge("please click the send button", np.zeros(1), Token()) is True
    body = server.requests[0]
    assert body["messages"][0]["content"] == TEXT_JUDGE_PROMPT and body["max_tokens"] == 3
    assert body["chat_template_kwargs"] == {"enable_thinking": False}


def test_the_http_transcriber_posts_the_speech_and_reads_the_text(fake):
    server = fake(transcribe=lambda seconds: f"language English<asr_text>{seconds:.2f} seconds")
    utterance = HttpTranscriber(server.url, "Qwen/Qwen3-ASR-1.7B", language="English").open()
    utterance.feed(np.full(8000, 0.3, np.float32), True)
    utterance.feed(np.zeros(4000, np.float32), False)
    transcript = utterance.stable(Token())
    assert transcript.text == "0.50 seconds" and transcript.audio_seconds == 0.75 and not transcript.reused
    assert server.transcriptions == [0.5]


def test_an_utterance_reuses_its_transcript_while_only_silence_follows_and_decodes_again_after_more_speech():
    decoded = []
    utterance = Buffered(lambda audio, token: decoded.append(len(audio)) or f"text {len(decoded)}")
    utterance.feed(np.full(4000, 0.3, np.float32), True)
    utterance.feed(np.zeros(4000, np.float32), False)
    assert utterance.stable(Token()).text == "text 1"
    utterance.feed(np.zeros(4000, np.float32), False)
    again = utterance.stable(Token())
    assert again.text == "text 1" and again.reused and utterance.partial() == "text 1"
    utterance.feed(np.full(4000, 0.3, np.float32), True)
    assert utterance.stable(Token()).text == "text 2"
    assert decoded == [8000, 16000]


def test_qwen_asr_output_tags_are_removed():
    assert clean_asr_text("language Chinese<asr_text>向下滚动。") == "向下滚动。"
    assert clean_asr_text(" plain text ") == "plain text"


def test_the_executor_prompts_name_the_line_limit_and_the_pointing_mode():
    grid, described = executor_prompt(4), executor_prompt(3, described=True)
    assert "at most 4 lines" in grid and "0..1000 grid" in grid and "click 300,800" in grid
    assert "at most 3 lines" in described and "never write coordinates" in described and 'click "the green Save button"' in described
    assert "{" not in grid and "{" not in described


def test_the_working_guide_and_the_drag_commands_are_in_the_prompt_only_when_asked():
    grid, described, bare = executor_prompt(4, guide=True), executor_prompt(4, described=True, guide=True), executor_prompt(4)
    assert "How to work:" in grid and "write drag X,Y on it, then move X,Y to where it should go, then release" in grid
    assert 'write drag "description" on it' in described and "drag X,Y" not in described
    assert grid.index("How to work:") < grid.index("Commands:") and "release                release the held button" in grid
    assert "How to work:" not in bare and "drag" not in bare and "release" not in bare
    assert "{" not in grid and "{" not in described


def test_the_keep_callback_sees_the_raw_text_including_prose(fake):
    server = fake(lambda body: Reply(["Sure.\n", "click 1,1\n"]))
    seen = []
    assert list(Executor(server.url, "m").stream("S", "go", None, [], [], Token(), keep=seen.append)) == ["click 1,1\n"]
    assert "".join(seen) == "Sure.\nclick 1,1\n"


def test_a_line_cut_by_the_token_limit_on_the_wire_is_not_sent(fake):
    server = fake(lambda body: Reply(["click 1,1\n", 'type "hel'], finish="length"))
    assert list(Executor(server.url, "m").stream("S", "go", None, [], [], Token())) == ["click 1,1\n"]


def test_early_lines_let_a_finished_click_out_before_its_newline():
    seen = []

    def pieces():
        for piece in ["click 500,", "30", "0", "\nscroll 3", "00\n", "click 7,8\n"]:
            seen.append(piece)
            yield piece, None

    lines = command_lines(pieces(), 4, early=True)
    assert next(lines) == "click 500,300\n" and seen[-1] == "0"
    assert list(lines) == ["scroll 300\n", "click 7,8\n"]


def test_early_lines_wait_for_coordinates_that_could_still_grow():
    def pieces(*texts):
        return ((t, None) for t in texts)

    assert list(command_lines(pieces("click 500,100", "0\n"), 4, early=True)) == ["click 500,1000\n"]
    assert list(command_lines(pieces("click 500,50", "\n"), 4, early=True)) == ["click 500,50\n"]
    assert list(command_lines(pieces("type \"hello 123\"", "\n"), 4, early=True)) == ['type "hello 123"\n']


def test_an_early_line_counts_towards_the_most_lines():
    assert list(command_lines(((t, None) for t in ["click 1,200", "\nclick 2,300", "\nclick 3,400\n"]), 2, early=True)) == ["click 1,200\n", "click 2,300\n"]
