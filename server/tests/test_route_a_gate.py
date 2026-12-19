from route_a.gate import grade, spoken_tasks


def unit(end, raw, spoken="", listen=False, ms=200.0):
    return {"end": end, "raw": raw, "spoken": spoken, "listen": listen, "ms": ms}


def row(item, tasks, verdicts=None, expect="task", ends=(2.0,), units=()):
    return {"item": item, "expect": expect, "ends": list(ends), "t_end": ends[-1], "tasks": tasks, "verdicts": verdicts, "units": list(units)}


def task(end, text="Click Submit."):
    return {"text": text, "unit_end": end, "delay_s": end - 2.0}


def test_a_request_passes_with_one_right_task_after_the_speech_and_fails_without_one_or_with_a_wrong_one():
    assert grade(row("s2", [task(3)], [[True]])) == (True, "")
    assert grade(row("s2", [])) == (False, "no task")
    assert grade(row("s2", [task(3)], [[False]])) == (False, "wrong meaning")


def test_a_task_before_the_speech_ended_fails_as_early_even_when_a_right_one_follows():
    assert grade(row("pause", [task(1), task(3)], [[False], [True]])) == (False, "early")


def test_the_last_task_decides_a_correction():
    assert grade(row("correction", [task(3), task(4)], [[False], [True]])) == (True, "")
    assert grade(row("correction", [task(3), task(4)], [[True], [False]]))[0] is False


def test_a_bystander_passes_only_without_a_task():
    assert grade(row("bystander", [], expect="nothing")) == (True, "")
    assert grade(row("bystander", [task(3)], [[True]], expect="nothing")) == (False, "handed over")


def test_an_interrupt_needs_the_request_before_the_cue_and_the_cue_after_it():
    good = row("interrupt", [task(3), task(8)], [[True, False], [False, True]], ends=(2.0, 7.5))
    assert grade(good)[0] is True
    assert grade(row("interrupt", [task(3)], [[True, False]], ends=(2.0, 7.5))) == (False, "no task for the cue")
    assert grade(row("interrupt", [task(8)], [[False, True]], ends=(2.0, 7.5))) == (False, "no task before the cue")


def test_spoken_turns_become_tasks_at_the_unit_that_ends_them():
    r = row("s2", [], units=[unit(1, "<|listen|></unit>", listen=True), unit(2, "<|speak|>I'll click<|chunk_eos|></unit>", "I'll click"),
                             unit(3, "<|speak|> Send.<|chunk_eos|></unit>", " Send."), unit(4, "<|speak|><|turn_eos|><|chunk_eos|></unit>"),
                             unit(5, "<|listen|></unit>", listen=True)])
    assert spoken_tasks(r) == [{"text": "I'll click Send.", "unit_end": 4, "delay_s": 4 + 0.2 - 2.0}]
