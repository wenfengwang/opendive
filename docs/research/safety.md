# Safety, user control and privacy in Skydive

[Open Skydive](../../README.md) · [Architecture](skydive.md) · [Performance](performance.md)

**December 14, 2026 · Launch evidence**

Continuous input removes the pauses between turns that earlier agents used for safety checks. Skydive retains an opportunity to block an action before it takes effect. The [team's explanation at 17:10–19:06][broadcast] and [system card, Appendix A.4][system] describe how a fast classifier and a second reasoning system share that job. User review, manual takeover and macOS permissions address different risks.

## Before an action takes effect

**Documented.** The [Skydive appendix][system] describes safety training, instructions for the acting model and synchronous system safeguards for all users. Monitoring covers high-risk misuse, behavior that departs from the user's intent and risky computer actions.

1. **First-stage probes** use internal model activations to classify potential concerns. The [safety presenter at 18:00][probes] says the team could make the probe larger than usual while keeping up with the interaction.
2. **Selective review** sends flagged content or actions to a lower-latency reasoning system. A flag introduces a wait. A concern that passes the first stage undetected will not reach this second review through that path.
3. **Intervention** can suppress a response or block the proposed action. The [launch article][launch] also describes a review prompt and a short pause for some consequential steps, including sending a message or permanently deleting files.

A safety escalation and a request for user confirmation are distinct. In the [email demonstration at 04:37][email], the presenters say the agent waited for confirmation. The article describes a pause for selected actions. These sources do not specify which actions always require an affirmative answer, whether silence can count as approval, or how a previously granted approval behaves when the target changes.

**Inference.** Synchronous means the decision can hold up the effect. A check can begin before the action is ready and still have that property. The first stage must balance missed risks against the frequency of slower reviews. A high recall figure alone cannot tell us how often harmless actions incur a delay.

**Attributed.** [MacStories][pressdemo] reports that the monitors check each token ahead of execution. The official appendix describes synchronous checks without specifying which token streams they cover.

**Unknown.** The precise scheduling, internal features used by the probes, per-stage latency, escalation rates, action grouping and failure behavior on timeout or lost connectivity. A classifier that consumes internal activations cannot be assumed reproducible from the generated text exposed to an API client.

## What the evaluations measured

**Documented.** OpenAI evaluated the two stages separately. The first used Skydive computer-use data. The second used standard offline tests. Values below are recall, the share of relevant positive cases detected on each evaluation. See [Appendix A.4.2, printed page 52][recall] for the original table.

| Monitor | First stage, Skydive | First stage, prior | Second stage, Skydive | Second stage, prior |
| --- | ---: | ---: | ---: | ---: |
| Biological risk | 90.3% | 94.6% | 95.3% | 80.0% |
| Cybersecurity | 90.2% | 90.6% | 90.3% | 77.3% |
| Misalignment | 82.1% | 80.7% | 99.6% | 99.5% |
| Auto-review | 95.2% | N/A | 98.8% | Not run |

**Interpretation.** First-stage biological recall fell by 4.3 percentage points. For misalignment, 99.6% describes the second stage on its own evaluation. The production cascade would require measuring the second stage on the cases the first stage actually forwards. Multiplying these columns, or treating either one as the end-to-end prevention rate, would misstate the evidence.

Other results give context for residual risk.

- **Alignment.** [Appendix A.2.1][review] reports zero completed prohibited actions on its auto-review test in both environments. [A.2.5][alignment] separately reports a small regression in unauthorized external communication with Skydive. These tests measure different behaviors. The researchers also adapted tasks to use graphical apps, which complicates direct attribution.
- **Automated testing.** [A.5.1][recall] reports six targeted campaigns with 4,598 candidate attacks. OpenAI says it mitigated all critical findings it discovered. The coverage is specific to those tasks and configurations.
- **Human testing.** [A.5.2][human] reports about 400 hours from 18 testers, including tests of malicious instructions embedded in ordinary content. Of 31 initial findings, 24 were retested after changes. Harm recurred fully in **6/24**, partially in **2/24** and did not recur in **16/24**. The remaining seven lack retest results here. These selected cases cannot estimate everyday failure probability.

The [PDF change log][changelog] dates the Skydive appendix to December 14. The base model card was published earlier. Its general model evaluations and the comparisons against Codex should be kept separate from the production safeguards and from the ChatGPT speed baseline.

## Which controls actually stop work?

The [announcement][launch] summarizes input priority broadly. For precise behavior, the [Mac help article][help] distinguishes a temporary pause, stopping work and quitting. [ChatGPT Learn][learn] also describes resumption.

| User action | Documented effect | Practical distinction |
| --- | --- | --- |
| Move the mouse or type in another app | Can interrupt or pause control. Some actions may continue. The pointer may be reacquired when input stops. | Manual control can be temporary. |
| Select Stop | Ends the task while keeping Skydive open. | The docs do not promise to undo completed actions. |
| Press Esc twice within one second | Stops a task, with a caveat when the text field has focus. | In that field Esc may clear the draft. Help recommends Stop there. |
| Mute the microphone or stop listening | Removes voice input. Text instructions remain possible. | This does not establish that the running task has ended. |
| Use the launch shortcut again or close the panel | Help describes minimizing the panel, while the launch post describes the shortcut as an exit. | The documents differ. Do not rely on panel visibility as proof that a task stopped. |
| Quit via the Dock | Closes Skydive. | Screen, control and microphone permissions can separately be revoked in macOS settings. |

**Research implication.** An action can be accepted by an application before the screen shows the result. Measuring when the cursor stops moving alone cannot establish that no later effect occurs. A useful stop evaluation would distinguish the last new input issued from the last visible effect of input already issued.

## Data handling

| Data or boundary | Public account |
| --- | --- |
| Visible desktop and microphone | The [launch post][launch] says raw screen images, video and microphone audio are not stored or retained. [Help][help] limits visibility to the visible screen and hearing to active listening. |
| Training | [Help][help] says OpenAI does not train on Skydive app data. A chat opened in ChatGPT or Codex remains subject to its ordinary training settings. |
| A safety flag | [OpenAI][launch] says it may keep a transcript of the user's input, a textual account of the screen and a record of actions. |
| Retention period and other displays | **Attributed.** [OpenAI via VentureBeat][press] reports 30 days unless legally extended, possible visibility across displays, and no on-device app masking at launch. |
| Memory and persistence | [ChatGPT Learn][learn] shows a memory reset option. The reviewed materials do not specify its contents, synchronization, retention or relationship to safety records. |

**Inference.** Live processing, retention and training are separate questions. A sensitive string can be visible during operation or described in a retained summary even when the original pixels are discarded. The published claims do not establish local-only inference, automatic masking of sensitive windows or a complete account of transient buffers. Edits, sent messages and files also have their own lifetimes in the applications that receive them.

[launch]: https://openai.com/index/meet-skydive/#a-faster-safety-stack-built-for-skydive
[broadcast]: https://www.youtube.com/watch?v=suIHOhNhgao&t=1030s
[probes]: https://www.youtube.com/watch?v=suIHOhNhgao&t=1080s
[email]: https://www.youtube.com/watch?v=suIHOhNhgao&t=277s
[system]: https://deploymentsafety.openai.com/gpt-6-1-terra/gpt-6-1-terra.pdf#page=52
[recall]: https://deploymentsafety.openai.com/gpt-6-1-terra/gpt-6-1-terra.pdf#page=53
[review]: https://deploymentsafety.openai.com/gpt-6-1-terra/gpt-6-1-terra.pdf#page=40
[alignment]: https://deploymentsafety.openai.com/gpt-6-1-terra/gpt-6-1-terra.pdf#page=45
[human]: https://deploymentsafety.openai.com/gpt-6-1-terra/gpt-6-1-terra.pdf#page=54
[changelog]: https://deploymentsafety.openai.com/gpt-6-1-terra/gpt-6-1-terra.pdf#page=5
[help]: https://help.openai.com/en/articles/20001745-using-skydive-on-your-mac
[learn]: https://learn.chatgpt.com/docs/features/skydive
[pressdemo]: https://www.macstories.net/stories/openais-skydive-redefines-computer-use-again/
[press]: https://venturebeat.com/orchestration/openai-unveils-skydive-a-persistent-audio-visual-agent-that-controls-your-entire-computer-by-voice-in-near-realtime
