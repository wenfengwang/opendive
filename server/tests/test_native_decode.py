import sys
from types import SimpleNamespace

import numpy as np
import pytest

from native_clock import Journal
from native_decode import Compare, Grammar, VERBS, decision, decode
from sd_server.native.layout import Step, WAIT


class Encoder:
    end = (1,)
    control_ids = {1, 2, 3}
    config = SimpleNamespace(max_output=48)
    pieces = {1: "<|im_end|>", 2: "<think>", 3: "<|tts_eos|>", 4: " enter", 5: " 文本", 6: "\n"}

    def __init__(self):
        self.tokenizer = SimpleNamespace(decode=lambda ids, **kw: "".join(self.pieces.get(i, chr(i)) for i in ids))

    def target(self, text):
        return tuple(map(ord, text))


class Scores:
    def __init__(self, *ranked):
        self.ids = ranked

    def best(self, allowed=None):
        return next(i for i in self.ids if allowed is None or i in allowed)

    def ranked(self):
        yield from self.ids


@pytest.fixture
def grammar():
    return Grammar(Encoder())


def play(grammar, mode, tokens, *, probe_wait=False):
    path = iter(tokens)
    seen = []

    def advance(token):
        seen.append(token)
        return next(path)

    ids, reason = decode(mode, grammar, next(path), advance, probe_wait=probe_wait)
    row, canonical = decision(grammar, ids, reason)
    assert tuple(seen) == ids[:-1]
    return row, canonical


def test_wait_is_inferred_only_in_masked_and_only_at_its_actual_first_id(grammar):
    first = Scores(2, 3, ord("<"), ord("c"))
    assert play(grammar, "masked", [first])[0]["kind"] == "inferred_wait"
    raw, _ = play(grammar, "reject", [first])
    assert raw["kind"] == "illegal_start" and raw["raw"] == "<think>" and raw["invalid"]
    free, _ = play(grammar, "free", [first, Scores(1)])
    assert free["raw"] == "<think>" and free["invalid"]
    assert play(grammar, "masked", [Scores(ord("<"))])[0]["raw"] == "<"


def test_raw_angle_must_finish_literal_wait_in_reject_and_free_tail_probe(grammar):
    tokens = [Scores(i) for i in grammar.words[WAIT] + (1,)]
    assert play(grammar, "reject", tokens)[0]["kind"] == "literal_wait"
    assert play(grammar, "free", [Scores(2), *tokens[1:]], probe_wait=True)[0]["kind"] == "literal_wait"
    for path in [tokens[:-1] + [Scores(3)], [tokens[0], Scores(ord("a"))]]:
        row, accepted = play(grammar, "reject", path)
        assert row["kind"] == "not_literal_wait" and row["invalid"] and accepted is None


def test_all_command_starts_and_shared_first_tokens_remain_reachable(grammar):
    assert grammar.words["release"][0] == grammar.words["rclick"][0]
    assert grammar.words["say"][0] == grammar.words["scroll"][0]
    assert grammar.words["drag"][0] == grammar.words["double"][0]
    args = dict(press=" tab", hotkey=" ctrl+a", wait=" 20", scroll=" -23,4", type=" abc", say=" 文本", release="", finish="")
    for verb in VERBS:
        command = verb + args.get(verb, " 1000,0")
        tokens = [Scores(2, i) for i in grammar.enc.target(command) + grammar.enc.end]
        row, accepted = play(grammar, "masked", tokens)
        assert row["kind"] == "command" and row["line"] == command
        assert accepted == grammar.enc.target(command) + grammar.enc.end
        tokens[0] = Scores(ord(verb[0]))
        assert play(grammar, "reject", tokens)[0]["line"] == command


def test_numeric_states_disallow_out_of_grid_empty_or_negative_points(grammar):
    for body, excluded in [(" ", "-,"), (" 0", "1"), (" 100", "12"), (" 1000,", "-"), (" 5,999", "0")]:
        options = grammar.numeric("click", body)
        assert all(ord(c) not in options for c in excluded)
        if body in (" ", " 0", " 100", " 1000,"):
            assert grammar.end not in options
    assert grammar.numeric("move", " 1000,1000") == (grammar.end,)
    assert ord("-") in grammar.numeric("scroll", " 3,")
    assert ord("-") not in grammar.numeric("wait", " ")


def test_lexical_states_use_full_token_pieces_but_not_controls_or_newlines(grammar):
    for verb, piece, answer in [("press", 4, "press enter"), ("say", 5, "say 文本")]:
        tokens = [Scores(ord(c)) for c in verb] + [Scores(2, 3, 6, piece), Scores(1)]
        row, canonical = play(grammar, "masked", tokens)
        assert row["line"] == answer and canonical != row["ids"]
    assert not grammar.lexical("say", " hi\nfinish", False)
    assert not grammar.lexical("press", " ctrl+a", True)
    assert not grammar.lexical("hotkey", " ctrl+", True)


def test_equal_prefix_rolls_back_all_shadow_commands_and_live_only_commits_accepted(monkeypatch):
    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(cuda=SimpleNamespace(synchronize=lambda: None)))
    enc = Encoder()
    enc.header = (8,)
    enc.config = SimpleNamespace(context=512, max_output=48)
    enc.tokenizer.audio_start, enc.tokenizer.audio_end = "[", "]"
    enc.tokenizer.encode = lambda s, **kw: enc.target(s)
    enc.results = lambda texts: (9,)
    enc.audio = lambda samples: ((91, 93, 10), ())
    enc.embeddings = lambda blocks: [i for b in blocks for i in b.ids]

    class Cache(list):
        def crop(self, pos):
            del self[pos:]

        def get_seq_length(self):
            return len(self)

        _seen_tokens = property(get_seq_length)

    policy = Compare.__new__(Compare)
    policy.cache = Cache()
    policy.grammar = Grammar(enc)
    policy.journal = Journal(enc, "segments")
    policy.forward = lambda inputs_embeds: policy.cache.extend(inputs_embeds)
    first = Scores(2, ord("<"), ord("f"))
    first.stats = lambda grammar: {"top": first.best()}

    def feed(ids):
        policy.cache.extend(ids)
        if ids == (10,):
            return first
        if ids == (2,):
            return Scores(1)
        if ids == (ord("<"),):
            return Scores(3)
        if ids == (3,):
            return Scores(1)
        return Scores(*range(128))

    policy.feed = feed
    policy.mode = "shared"
    row = policy.decide(Step(np.empty(0)))
    assert row["masked"]["kind"] == "inferred_wait" and row["wait_probe"]["invalid"]
    assert policy.cache == [8, 9, 91, 93]
    first.ids = (2, ord("f"), ord("<"))
    row = policy.decide(Step(np.empty(0)))
    assert row["masked"]["line"] == "finish" and row["reject"]["invalid"]
    assert policy.cache == [8, 9, 91, 93, 91, 93]
    policy.mode = "masked"
    issued = policy.decide(Step(np.empty(0)))
    assert issued["line"] == "finish" and policy.cache[-8:] == [10, *map(ord, "finish"), 1]


def test_partial_lines_cannot_execute_even_under_constraints(grammar):
    grammar.enc.config = SimpleNamespace(max_output=7)
    row, accepted = play(grammar, "masked", [Scores(ord(c)) for c in "click 1"])
    assert row["kind"] == "truncated" and row["invalid"] and accepted is None
    row, accepted = decision(grammar, grammar.enc.target("click 1,2\nfinish") + (1,), "decoded")
    assert row["invalid"] and accepted is None
