# How OpenAI Skydive works

[Open Skydive](../../README.md) · [Performance evidence](performance.md) · [Safety and privacy](safety.md) · [Session signaling](how-realtime-sd-works.md)

**December 14, 2026 · Launch research · Updated December 15 with Mac app evidence**

The most important change is **when new information can affect an action**. During a press demonstration, [MacStories editor Federico Viticci][press] asked Skydive over a speaker to build a shortcut for his site's RSS feed. He reports that the Shortcuts editor was already open before he finished the request. The workflow later stopped at an Apple permission prompt.

The [launch article][build] describes a continuous desktop video feed and speech entering the model as native audio tokens. The [engineering discussion, 04:56–06:18][runtime] describes how both inputs arrive while the model reasons and acts. The earlier ChatGPT comparison used the same named model, GPT-6.1 Terra. That makes the surrounding system central to explaining the speedup.

## How to read the evidence

- **Documented** means a product document, a public presentation by the team or a published evaluation says so. Performance figures are OpenAI's measurements.
- **Attributed** identifies an engineer's public comment or a journalist's account. It carries the scope of that statement.
- **Observed** identifies evidence in the installed Mac app. The [teardown](skydive-teardown.md#how-to-read-the-evidence) describes what static inspection can establish.
- **Inference** describes a consequence or plausible explanation. **Unknown** marks details the reviewed sources do not settle.
- **Context** describes another product, API or OS capability. It helps explain boundaries without establishing that Skydive uses it.

Broadcast references rely on automatic captions. A [follow-up check](skydive-media-path.md#how-to-read-the-evidence) could not retrieve them again. The notes below use the presenters' first names when identifying a speaker from those captions.

## What changed in the interaction loop

**Documented.** In the earlier interaction described by OpenAI, the model requested a screenshot, received it, decided what to do and requested another observation after acting. With Skydive, desktop updates can keep arriving during execution. The [launch illustration][build] shows several actions against uninterrupted video and audio. It gives no frame rate or action interval. The [public computer-use guide][computer] also shows that one conventional turn can contain several ordered actions before the next screenshot. The original [Computer-Using Agent research][cua] gives historical context for this screenshot loop. The launch speed comparison uses Terra on both sides.

**Conceptual timeline.** Horizontal position illustrates ordering only. The safety checks apply to proposed actions and responses. The diagram does not specify thread boundaries or message formats.

```text
Time advances to the right →

Earlier interaction
Screen      snapshot A                               snapshot B
Model                  interpret → request actions              interpret
Desktop                                           act

Skydive
Screen      ────────── visible desktop updates throughout ──────────────
Voice       ─────── request still in progress ─────── correction ──────
Model             interpret → propose       observe → revise → propose
Checks                         review                          review
Desktop                            act → panel opens               act
```

**Inference.** A new frame need not wait for the model to ask for it. Some observation and transport time can overlap work already in progress. A decision that depends on the contents of a newly opened panel still has to wait for the relevant pixels. The [performance note](performance.md) explains which delays this distinction can plausibly reduce.

## Model and available interfaces

| Question | Public evidence | Boundary |
| --- | --- | --- |
| Which model acts? | The [Skydive appendix, A.1][model] names **GPT-6.1 Terra** and compares Terra in different execution environments. The [Terra announcement][terra] emphasizes efficiency, visual reasoning and precise computer use. | The model name alone gives no checkpoint hash, parameter count or equality of serving settings. |
| How do the inputs meet? | In the [broadcast][runtime], the team describes video, native audio and reasoning as interleaved while actions run. [Engadget][engadget] reports Ari Weinstein describing one model handling those activities. | This supports a shared acting model. Media encoders, auxiliary services and the separate safety reviewer can still exist. |
| What training made this possible? | The [research discussion at 20:14][research] credits pretraining, reinforcement learning, post-training and inference work. The [Terra card, §2][card] refers to the same types of training and data as [GPT-6 Astra][astra]. | No Skydive-specific data mixture, demonstration source, reward for low latency, model architecture or training recipe is given. |
| What can a developer call? | The [public Terra model page][api] lists text input/output, image input, streaming and computer use. It lists audio and video as unsupported. | Public response streaming does not by itself expose continuous audiovisual input. The reviewed docs do not identify a public Skydive endpoint. |

A useful distinction for Open Skydive is that **a named model, an API contract and a deployed product describe different things**. A sequence of still images might represent a screen over time. The Terra API page alone cannot explain the direct audio path, how fresh images enter ongoing inference, or how actions leave it. Conversely, the product's behavior does not prove that OpenAI trained a new set of weights.

### Same model, different tools

A **harness** is the software that supplies context, makes tools available and returns the effects of an action to the model. For a repository question, a coding agent could run a command and read its output. A desktop agent could operate a terminal window and read the result on screen. Both routes can answer the same question, but the second depends on the right window being visible and in focus.

The [system card comparison][model] evaluates GPT-6.1 Terra in the Codex and Skydive harnesses. The [visual reaction benchmark](performance.md) uses earlier ChatGPT Computer Use as its baseline. Those figures do not measure a speed difference between Codex and Skydive.

## Real-time vision and audio

### Desktop video

**Documented.** Skydive observes the visible desktop across applications, including while acting. [OpenAI][build] describes video at the desktop boundary and images entering the inference stack. Both descriptions can hold if the system selects or encodes frames along the way. [ChatGPT Learn][learn] explicitly includes scrolling, clicking and typing during speech.

**Attributed.** OpenAI's Justin Uberti identified **WebRTC** in a [quote post][uberti] of a [question about desktop video][question]. He left the accompanying question about on-device inference unanswered.

**Observed.** The [Mac app](skydive-teardown.md#screen-capture) uses ScreenCaptureKit and has a capture setting that defaults to 60 fps. It exposes a separate cadence for model input and a setting to exclude its own windows. Its [WebRTC transport](skydive-teardown.md#transport) supports H.264 desktop video and Opus audio.

**Inference.** Three rates matter independently. The display refreshes, the capture/transport path delivers pictures, and the model consumes visual updates. Consider a dialog that briefly covers a button. The screen may refresh many times while just one useful change reaches the model. A fast link can still carry stale frames if they queue. The useful quantity is the age of the observation that informed a decision.

**Unknown.** The production resolution and cadence at the model, frame dropping, changed-region detection, visual token count, OCR, cross-display synchronization and the exact representation of time inside the model.

### Microphone and steering

**Documented.** In listening mode, speech enters the model as a [stream of audio tokens][build]. A person can switch to typing or redirect the task in progress. At [05:38–06:18][audio], Ryan distinguishes instructions from background discussion about what to draw. The [Mac help article][help] describes muting and the optional microphone permission.

**Inference.** The acting model can use partial speech before the end of an utterance. Waiting for a complete transcript on every turn would be inconsistent with that behavior. A parallel transcript for review remains possible. Recognizing that someone is addressing the assistant gives no assurance about the speaker's identity or authority.

**Observed.** The [audio pipeline](skydive-teardown.md#audio) accepts 48 kHz stereo PCM before WebRTC encoding. The app can mix system audio into the captured sound.

**Unknown.** The audio tokenizer, its exact location, packet duration, speech detection in the service, echo handling, alignment with video and whether the client sends system audio by default.

## Inference and transport

**Documented.** OpenAI [rebuilt the desktop connection and optimized media delivery into inference][build]. The team describes the model, network and client as joint constraints at [05:08–05:36][network]. It also removed the old turn boundaries that used to make safety checks convenient. The new checks can still hold a proposed action before execution. [Safety discussion, 17:10–19:06][checks]

**Inference.** The system must preserve enough recent context to relate a correction to the visible task. For instance, after a user says to move *that* legend, the previous instruction, the chart and the current selection all matter. A long-lived inference session and a series of requests that reuse prior context could both support some of these behaviors. The demos cannot identify which state resides on a model worker, in a client or between services.

### Related systems and the limits of comparison

| Public system | What it establishes | What remains unverified for Skydive |
| --- | --- | --- |
| [OpenAI voice infrastructure][voice] | WebRTC can terminate at a stateful service behind packet relays. Internal services can use other protocols. | The routing path, session ownership and protocol from that edge to Terra. |
| [GPT-Live engineering report][live] | OpenAI has described stateful inference, replacement workers prepared with existing context and faster session setup with WARP. | Session handoff, cache reuse, compaction policy and WARP use. Faster connection setup alone would not explain repeated clicks in an active session. |
| [GPT-Live delegation guide][delegate] | Its voice frontend passes image interpretation to a vision-capable backend. | A voice model delegating Skydive's vision or actions to Terra. The launch account instead places both inputs at the acting model. |
| [Ultrafast preview][ultra] | OpenAI disclosed Cerebras hardware and output throughput for GPT-5.6 Sol on a named API tier. | The accelerator, region, batching, quantization, use of speculative decoding, token throughput and scheduling behind Skydive's Default and Fastest modes. |

## Desktop control and feedback

**Documented.** [Mac setup and control instructions][help] distinguish Screen Recording for vision, Accessibility or Device Control and Data Access for input, and an optional microphone. Skydive can move its pointer, click, type and scroll. It can also present text, pointers and drawings over an app. [ChatGPT Learn][learn] describes typing instructions to Skydive as it operates another app.

**Observed.** On the v1 WebRTC path the server sends [structured command updates](skydive-media-path.md#7-actions). Each update identifies a command, its phase and the capture time of the picture that informed it. The Mac can preview the target while the command is forming and wait until the command is ready before clicking. The [teardown](skydive-teardown.md#4-user-control) also found checks for stale input and user takeover.

**Inference.** Pointing to a toolbar and editing a document have different effects. A transient annotation can guide the user without saving an edit. For coordinate clicks the intended control must still be at the chosen location. For ordinary typing the right field must still have focus. Window motion, scaling and a human taking over can invalidate an otherwise correct decision. OpenAI does not publish the event ordering or target validation procedure.

**Context.** On macOS, [ScreenCaptureKit][capture] can supply display or window frames and distinct audio streams. [Quartz events][quartz] can carry synthetic input. Permissions alone do not identify either API or show that Terra receives an Accessibility tree, DOM, clipboard, or app-specific commands. The [ordinary Computer Use documentation][legacy] describes its own app approvals and locked-use options. [MacStories][press] reports that launch-day Skydive did not operate on a locked Mac.

## What the launch demonstrations establish

| Broadcast segment | What the presenters describe | Limit of the evidence |
| --- | --- | --- |
| [03:25–04:43 · Gmail][email] | They revise a draft verbally and confirm sending. | A single observed confirmation leaves the policy for other actions open. |
| [06:21–07:05 · Video search][video] | The presenter notes a missed moment, gives another cue and asks for a pause on the desired scene. | Real-time steering allows error recovery. Exact frame selection on the first attempt remains fallible. |
| [07:09–07:44 · Photo Booth][booth] | The team asks for labels and scorekeeping over a visible camera preview. | Desktop video can expose the preview. Direct camera access is unnecessary to explain this example. |
| [10:19–10:49 · Illustrator][draw] | The presenters distinguish screen drawings from operations inside Illustrator and ask for a moving clock hand. | This illustrates the two output surfaces and sensitivity to elapsed time. It does not disclose a clock API or timing precision. |

## Implications for Open Skydive

Three questions would change what Open Skydive can realistically claim. First, can a new observation change a pending decision while an earlier action runs? Second, how often does a correction arrive too late to prevent an unwanted effect? Third, does faster reaction improve completion at comparable quality and cost? The [timing analysis](performance.md) and [safety evidence](safety.md) identify what public results answer and what remains unmeasured.

## Primary source guide

- [Meet Skydive][launch] covers data flow, interaction, speed claims and limitations. The target-click results appear in the animation under *A new era of computing*.
- [OpenAI's broadcast][broadcast] explains the interaction at 04:56, safety at 17:10, and training and evaluation at 20:14.
- [GPT-6.1 Terra system card][card] gives the model background. [Appendix A.1 in the PDF][model] names the model and describes evaluations. The [launch article][build] provides the evidence for native audio tokens and continuous desktop video.
- [Using Skydive on your Mac][help] and [ChatGPT Learn][learn] describe the controls. [Terra's API reference][api] describes the developer-facing model separately.

[launch]: https://openai.com/index/meet-skydive/
[build]: https://openai.com/index/meet-skydive/#how-we-built-this
[model]: https://deploymentsafety.openai.com/gpt-6-1-terra/gpt-6-1-terra.pdf#page=39
[card]: https://deploymentsafety.openai.com/gpt-6-1-terra/skydive
[astra]: https://deploymentsafety.openai.com/gpt-6-astra/model-data-and-training
[terra]: https://openai.com/index/introducing-gpt-6-1-terra/
[api]: https://developers.openai.com/api/docs/models/gpt-6.1-terra
[computer]: https://developers.openai.com/api/docs/guides/tools-computer-use
[cua]: https://openai.com/index/computer-using-agent/
[press]: https://www.macstories.net/stories/openais-skydive-redefines-computer-use-again/
[help]: https://help.openai.com/en/articles/20001745-using-skydive-on-your-mac
[learn]: https://learn.chatgpt.com/docs/features/skydive
[legacy]: https://learn.chatgpt.com/docs/computer-use
[question]: https://x.com/ramkumarkoppu/status/2132616400846155832
[uberti]: https://x.com/juberti/status/2132623396823523543
[engadget]: https://www.engadget.com/2345641/chatgpt-can-now-use-your-computer-while-you-tell-it-what-to-do/
[voice]: https://openai.com/index/delivering-low-latency-voice-ai-at-scale/
[live]: https://openai.com/index/continuous-voice-interaction-with-gpt-live/
[delegate]: https://developers.openai.com/api/docs/guides/live-delegation#add-images-and-visual-context
[ultra]: https://openai.com/index/previewing-ultrafast/
[capture]: https://developer.apple.com/documentation/screencapturekit/capturing-screen-content-in-macos
[quartz]: https://developer.apple.com/documentation/coregraphics/cgevent
[broadcast]: https://www.youtube.com/watch?v=suIHOhNhgao
[runtime]: https://www.youtube.com/watch?v=suIHOhNhgao&t=296s
[network]: https://www.youtube.com/watch?v=suIHOhNhgao&t=308s
[audio]: https://www.youtube.com/watch?v=suIHOhNhgao&t=338s
[research]: https://www.youtube.com/watch?v=suIHOhNhgao&t=1214s
[checks]: https://www.youtube.com/watch?v=suIHOhNhgao&t=1030s
[email]: https://www.youtube.com/watch?v=suIHOhNhgao&t=205s
[video]: https://www.youtube.com/watch?v=suIHOhNhgao&t=381s
[booth]: https://www.youtube.com/watch?v=suIHOhNhgao&t=429s
[draw]: https://www.youtube.com/watch?v=suIHOhNhgao&t=619s
