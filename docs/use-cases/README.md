# Use cases

[Progress](../progress.md) · [Roadmap](../roadmap.md) · [Acceptance criteria](../product-spec.md)

Each case has a stable ID. For the same case, record simulated results separately from live acceptance. A visible button alone does not count as a pass.

| ID | User action | Expected result | First check | Product requirement |
| --- | --- | --- | --- | --- |
| UC-001 | Start a two-paragraph introduction | One draft receives the requested text. Repeated completion creates no second draft. | P1 sample | P0-05 |
| UC-002 | Speak a request, then switch to typed input | The task keeps its context and listening can be turned off independently. | P3 | P0-01, P0-03 |
| [UC-003](UC-003.md) | Replace two paragraphs with one Chinese sentence | The latest instruction wins even if the earlier answer arrives last. | P1 sample | P0-06 |
| UC-004 | Take over and type a personal edit | The agent yields conflicting input and preserves the user's text. | P1 simulated takeover, P4 physical input | P0-06, P0-07 |
| UC-005 | Stop a stalled model | The partial draft remains. A pending result cannot resume the task. | P1 controlled model | P0-07 |
| UC-006 | Switch to a different note with the same title | Withhold input until the target can be verified. | P3 observation, P4 execution | P0-04 |
| UC-007 | Redirect one of two tasks | Only the selected task changes. A background result leaves focus alone. | P5 | C1, C2 |
| UC-008 | Pause, correct and then explicitly resume | No action occurs during the pause. Only the latest instruction can continue. | P1 sample | P0-07 |
| UC-009 | End a session with work pending | Clear the temporary draft in the demo. A late result cannot enter a new session. Preserve any real user-created artifacts in later trials. | P1 sample | Section 3 |
| [UC-010](UC-010.md) | Decline or revoke permission to use a hosted model | No new outbound content or retries. A running local task keeps its scope. | P2 transport tests | Section 4 |
