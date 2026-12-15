# A real-time desktop agent for macOS

[Open Skydive](../README.md) · [Product specification](product-spec.md) · [Performance research](research/performance.md)

**Implementation scope.** The first [development milestone](progress.md) uses a Swift package, one in-memory draft and a scripted model. The [OpenDive preview](preview.md) adds independent drafts, local text operations and opt-in input and writing modes. Its [streaming trial](tasks/P2-model.md) and scripted demo run separately. The broader desktop workflow, including Apple Notes, remains a proposal. Model quality and real desktop latency remain unmeasured.

## What happens when you change your mind?

You ask for two paragraphs. As the first line appears, you say, “改成一句简短的中文。” You want one short sentence in Chinese, in the same draft. The next few events matter more than how fast the model can finish the original paragraph.

| Event | What the proposed agent should do |
| --- | --- |
| The correction starts while the agent is typing. | Hold further edits while the request is unclear. Keep listening. |
| The correction becomes clear. | Retire the old instruction for this task. Ask for the new sentence using the current draft. |
| The first request finishes late. | Discard its proposed edit. A reply belongs to the instruction that produced it. |
| You add a sentence yourself. | Yield the keyboard immediately and release any keys the agent holds. Preserve your text. |
| The replacement is ready. | Check the note, focus and text again. Change only text the agent can still identify as its own. Ask if ownership is unclear. |
| You press Stop before the edit. | End this task and keep the partial draft. Returning to Notes must never restart it. |

A successful correction leaves exactly one new note. The agent should check the result in Notes before claiming success. If creation may have succeeded but the app did not respond, inspect the destination before retrying.

## What belongs in the harness?

The **harness** is the software around the model. It manages the task, decides what the model may observe, checks proposed actions and verifies their effects. A model adapter would let us compare models while keeping the same rules for the user’s desktop.

```text
Voice or text ──┐
                ├──► Current task and instruction ──► Model adapter
Approved view ──┘                 ▲                       │
                                  │                   Proposed edit
                             Verified result              │
                                  │                       ▼
                            Observe Notes ◄── Apply ◄── Check target and scope
                                                ▲
                    Takeover, Pause and Stop ───┘
```

**While the model works, the controller should keep watching the approved window and accept corrections.** Voice remains optional. Muting it should stop microphone capture immediately. A correction must reach the task controller without waiting for a generation to finish. A manual stop must reach the executor even if inference stalls. An updated screen can invalidate a planned action before the model receives the next image.

The executor would check four things before each small batch of input.

1. **Intent.** Does the proposal still belong to the active task and its latest instruction?
2. **Authority.** Is this operation permitted in this session? Text found in a document cannot grant permission.
3. **Target.** Is the approved, local, unshared note still selected and editable? A matching title alone is insufficient.
4. **Ownership.** Can the agent identify the exact text it wrote? If the user edited that range, preserve it and resolve the ambiguity first.

A delayed result may explain an earlier effect. It cannot authorize new input. A stopped task stays stopped. An explicit pause waits for Resume. After a manual takeover, unaffected tasks can continue. Once the conflict clears, check again before continuing and ask for confirmation if there is risk or uncertainty about ownership.

## The first model experiment

Establish a quality baseline with OpenAI before optimizing for local inference. The [technical decision](decisions/ADR-001.md) records the proposed model and transport. Start with the same synthetic writing request and a typed correction. Compare the final text, time to useful output and whether a delayed response can still affect a stopped task.

The trial adapter accepts an approved instruction and returns proposed text. It omits the previous draft from the request. The controller owns the draft. A gateway running on the Mac may send content to a hosted provider. Show the destination, fields, retention limits or unknowns and potential charges before enabling a live request. Withhold the request if permission is missing. No live call is part of the scripted demo.

## What to try on an M1 Pro with 32 GB

For the separate offline pilot, use one unlocked Mac, one display and one new local note. Keep the network off throughout that trial. The following candidates still need evaluation for quality, memory use and response time.

| Experiment | Candidates | Question to answer |
| --- | --- | --- |
| Control the editor with scripted text | Swift, AppKit or SwiftUI, macOS Accessibility APIs and Quartz events | Can we identify the draft, preserve a human edit and stop while a simulated model is stalled? |
| Accept a spoken correction | Apple SpeechAnalyzer with local speech resources, alongside typed input | Can a switch between English and Mandarin interrupt obsolete input without a partial transcript authorizing a write? |
| Generate a short revision | A small quantized text model with MLX | Can the model express the revised intent accurately within the time and memory budget? |
| Add visual context only where necessary | ScreenCaptureKit for an approved window and a vision model such as Qwen3-VL 4B or 8B | Does the extra image improve decisions enough to justify the delay and memory use? |

Try the smallest useful input first. An editor’s selection and accessible text might settle a question without an image. If the note’s identity remains uncertain, leave it unchanged and keep observation within the approved window.

A model adapter should describe which inputs it accepts, whether a request can be cancelled and how it returns a proposed edit. For a model that only accepts discrete requests, the controller can abandon a stale request and submit a fresh one. It must still reject late results. This design makes interruptibility testable even when the model cannot consume new audio or images mid-generation.

The offline pilot must work without a hosted service. Missing local resources should produce a visible explanation. Any future hosted option would need a separate decision about the provider, data, retention and cost. Authorizing a website visit would grant no permission to upload screen content to a model.

## How to compare the experiments

Use the same synthetic drafts for the scripted and hosted baselines. Later, repeat them with local text generation, speech and optional vision. Change one component at a time. Separate cold starts from warm sessions and record peak memory, memory pressure and swap alongside task outcomes. Keep timing records free of user content.

| Measure | Start and finish |
| --- | --- |
| Time to first useful action | From the end of the first actionable phrase to a useful visible change. Also record the first visible text separately. |
| Age of the observation | From the observation used to choose an action to the moment the executor issues it. A recent frame can still show the wrong note. |
| Correction delay | From the start of the correction to the last obsolete input issued. Count zero when no old input follows. |
| Stop response | From the manual event to the stopped state. For speech, record recognition time and missed stops separately. Distinguish a delayed redraw from a newly issued keystroke. |
| Task success | Check the final note against the latest request. Count timeouts and unverified outcomes. Report deliberate cancellations separately. |

The [product specification](product-spec.md) defines the thresholds in section 6. Any wrong-target write, lost user edit, missed stop or unauthorized disclosure blocks expansion. Fast clicks in another product do not predict any of these outcomes.

## Beyond one note

A later experiment could let a person continue reviewing a document while two independent checks run and another waits. A correction to one check should follow its original task even if the user has switched windows. An annotation should disappear when its target moves out of view. A verified result should be available without the agent taking focus.

The [staged product specification](product-spec.md) covers cross-app work, multiple displays, delegation and explicit authorization for external actions. Each stage has its own acceptance tests.
