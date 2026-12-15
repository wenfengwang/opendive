# North star

**Press Start, and it feels like a person lives in your screen.** You talk to them the way you talk to someone sitting next to you, and they help you get things done on your Mac.

## The metric

**Done without repair:** the share of spoken requests that OpenDive completes correctly without the user having to repeat, correct or fix anything afterwards.

A request counts as repaired if the user says it again, corrects it ("no, the other one", "not that"), undoes the result, or finishes the job by hand.

## Guardrails

A higher score never justifies breaking these. Each one is what makes the conversation feel human.

| Guardrail | Target | Why it matters |
| --- | --- | --- |
| Reply onset: end of the user's speech → first audible reply or visible action | median ≤ 1 s | A person answers right away. Silence after a request feels like a machine thinking. |
| Barge-in: user starts speaking → OpenDive's voice stops | ≤ 300 ms | A person stops talking when you interrupt. |
| Takeover: user touches the mouse or keyboard → OpenDive stops acting | ≤ 100 ms | A person lets go when you reach for the mouse. |
| Unwanted outward actions: sends, deletes, purchases or posts the user did not ask for | 0 | A person asks before doing something that can't be undone. |

## How we measure

Every session writes local timing events: user speech start and end, first reply audio, first action, barge-in, takeover and every action performed. The reply onset, barge-in and takeover guardrails are computed from these logs. Done without repair is scored by replaying recorded sessions against a fixed scenario set and by reviewing real sessions.
