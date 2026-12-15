# Open questions

**Status:** December 15, 2026. Each entry says why it is open, what it affects and what will close it. Read with [North star](north-star.md), [Session engine](session-engine.md) and [User journey](user-journey.md).

| # | Question | Affects | Status |
| --- | --- | --- | --- |
| 1 | Can the gateway path reach a reply onset of 1 s or less? | North star guardrail | Waiting for the end-to-end measurement |
| 2 | Does staging while the user speaks actually save time? | Reply onset, design of the turn loop | Waiting for the end-to-end measurement |
| 3 | Should OpenDive self-host a model to get Skydive's continuous media path? | Architecture, the "OpenAI models only" rule | Research running |
| 4 | Can one step carry several frames, or a short video, to Astra? | What the model sees between steps | Experiment running |
| 5 | Where exactly does Skydive turn audio and video into tokens? | How much of Skydive we can copy | Mostly answered, one check left |
| 6 | Is on-device speech synthesis acceptable for OpenDive's voice? | "Feels like a person", the "OpenAI models only" rule | Needs a product decision |
| 7 | How does OpenDive tell speech meant for it from other speech? | Done without repair, unwanted actions | Not designed |
| 8 | Which model per step: Astra, Terra or both? | Latency, accuracy of clicks, ability to hear | Waiting for measurements |
| 9 | What do on-screen marks and writing look like? | The "any form" response | Not designed |
| 10 | What does first launch look like? | First-run drop-off, permissions | Deferred by the user |
| 11 | Does the gateway need a key? | Settings, first-run flow | Waiting for the end-to-end test |
| 12 | What does an always-on session cost? | Users' usage allowance | Not measured |
| 13 | How is OpenDive signed, notarized and updated? | Shipping to real users | Not started |
| 14 | Corrections to the earlier Skydive research note | Accuracy of our research | Pending |

## 1. Reply onset on the gateway path

**Background.** The north star requires the first spoken reply or visible action within 1 s (median) of the user finishing a sentence. Skydive feeds audio and frames into a model that is already running. Through the Magpie gateway, each step is a separate Responses request: the model starts reading only when asked to answer. In our earlier [real-time experiments](../research/realtime-experiments.md), Astra with recorded audio took a median of about 2.3 s to a complete decision, and voice activity detection adds about 500 ms of silence before a turn even ends.

**Impact.** If the first word arrives after 2–3 s, conversation feels like talking to a machine, and the core promise of the product is not met.

**Closes when.** The integration step reports measured onset (speech end → first text, first spoken line, first command) against the real gateway. If it misses 1 s, options in order of cost: shorter silence threshold with speculative requests cancelled when speech resumes; a short spoken acknowledgement generated on the Mac while the model works; a smaller, faster model for the first reply; the self-hosted path (question 3).

## 2. Does staging help?

**Background.** The design uploads audio fragments and the newest frame with `generate: false` while the user is still speaking, so only a small final request remains. But in the earlier experiments every staging acknowledgement reported zero input tokens. That suggests the service stores the items without encoding them until a reply is requested.

**Impact.** If nothing is processed early, staging saves only upload time, which is tiny on a local gateway. Its complexity would then buy little, and reply onset would depend almost entirely on model speed.

**Closes when.** The end-to-end test compares staged and unstaged requests on the same clips. Keep staging only if it measurably lowers onset.

## 3. Self-hosting for a continuous media path

**Background.** Skydive's speed and "sees while it acts" quality come from OpenAI's private inference service, which injects new frames and audio into a generation that is still running. Neither public APIs nor the gateway offer this: a running reply cannot take new input (`response.steer` is rejected) and there is no realtime endpoint for OpenAI models. The only way to own that loop is to run an open-weight model that takes audio and images natively, on a serving stack we control.

**Impact.** This is the biggest architectural fork. Self-hosting could close the gap with Skydive but breaks the current rule of using only OpenAI models through the gateway, and brings hardware, quality and maintenance costs.

**Closes when.** The research in progress lands in `docs/research/self-hosted-omni-models.md` (candidate models, whether mid-generation injection works today, Mac feasibility, latency, licences). Then the user decides whether to keep the gateway-only rule.

## 4. Several frames per step

**Background.** OpenAI says Astra encodes video frames jointly, but the gateway lists Astra's inputs as text, image and audio only. Today each step sends a single still, so the model misses what happened between steps (an animation, a dialog that flashed, a page that scrolled).

**Impact.** If Astra understands an ordered set of frames or a short clip, each step can carry the last second or two of the screen, which narrows the gap with Skydive's continuous video.

**Closes when.** The experiment in progress reports in `docs/research/astra-multiframe.md`: accuracy on motion and order questions, whether MP4 is accepted, token cost and latency per frame. The step protocol is then updated with the recommended frames, resolution and labels.

## 5. Where Skydive tokenizes media

**Background.** Evidence says Skydive's client only captures, encodes (H.264 video, Opus audio) and sends media over WebRTC. Tokenization happens on OpenAI's servers inside the proprietary GPT-6.1 Terra model. The client links no machine-learning framework and contains no tokenizer strings, and server telemetry names such as `n_input_embeddings` and `input_frame_injected_ts` point to server-side injection. Confidence is high but inferred: static analysis cannot see a model downloaded at run time.

**Impact.** It confirms that no client-side work can turn the gateway into a token stream; what the server accepts decides the media path.

**Closes when.** A scan of the whole ChatGPT app bundle for model files (Core ML, ONNX, GGUF, safetensors, tokenizer vocabularies) comes back empty. The re-run of the two research sweeps that hit rate limits (engineers' statements, public API capabilities) is also in progress and will update `docs/research/skydive-media-path.md`.

## 6. OpenDive's voice

**Background.** OpenDive talks back; Skydive does not (it answers only with on-screen labels and drawings). The gateway has no OpenAI voice model, so OpenDive speaks with the Mac's on-device speech synthesizer, sentence by sentence.

**Impact.** Voice quality strongly shapes whether OpenDive feels like a person. A system voice can sound robotic. It also raises whether an Apple voice fits the instruction to use only OpenAI models; it is not a language model, but it is a non-OpenAI voice. Because OpenDive speaks, echo cancellation must stay on, unlike Skydive.

**Closes when.** The user confirms on-device speech is acceptable, or chooses to wait for an OpenAI voice model on the gateway, or to answer on screen only, like Skydive.

## 7. Who is OpenDive being spoken to?

**Background.** The microphone is open for the whole session. It hears phone calls, colleagues, music and video audio. In Skydive's broadcast, the presenters' explanations, side remarks and commands all reached the same microphone. Today the design sends every utterance to the model and relies on the model to ignore what was not meant for it.

**Impact.** Wrongly treating background speech as a request causes unwanted actions and replies, the fastest way to lose trust. Ignoring real requests breaks "done without repair".

**Closes when.** A design is chosen and tested on recorded mixed-speech sessions, for example: the model decides from native audio with explicit instructions; a fast local check of whether speech is addressed to OpenDive before a step is started; tighter rules while OpenDive is acting.

## 8. Which model per step

**Background.** Only `codex/gpt-6.3-astra` accepts audio on the gateway, so it is the default. Skydive itself runs GPT-6.1 Terra, which OpenAI describes as strong at computer use, and Terra was faster on text in our experiments. Terra cannot hear audio through the gateway.

**Impact.** Click accuracy, latency and whether the model hears tone and non-speech sound all depend on this choice.

**Closes when.** Measurements compare Astra alone with a split (Astra for steps that carry speech, Terra with a local transcript for follow-up steps after actions) on the same scenarios.

## 9. Marks and on-screen writing

**Background.** OpenDive can point at and circle things on screen. Skydive has a much richer drawing language (boxes, fills, lines, labels, ink with several pens) and uses it as its main way of answering. The user journey leaves this open.

**Impact.** Marks are how OpenDive shows instead of tells. Poor marks make answers harder to follow; too many make the screen noisy.

**Closes when.** A visual design for marks exists (Figma), and the command grammar is extended to match.

## 10. First launch

**Background.** A session needs Microphone, Speech Recognition, Screen Recording and Accessibility, plus a reachable gateway. Today missing permissions are requested on first Start and explained in one line. The user has deferred designing onboarding.

**Impact.** Four permission prompts at once is where new users are most likely to give up.

**Closes when.** The user designs onboarding.

## 11. Gateway key

**Background.** The gateway's model list answers without a key. Whether `/v1/responses` needs one is unknown until the end-to-end test. The key, if needed, is typed by the user in Settings and kept in the login Keychain.

**Impact.** Decides whether Settings and first launch must ask for a key.

**Closes when.** The end-to-end test runs against the gateway.

## 12. Cost of an always-on session

**Background.** Sessions never end on their own. Every utterance and every action step is a model request with audio and an image; idle frames may be staged too.

**Impact.** A forgotten session or a talkative room can drain a usage allowance. The user accepted this tradeoff, but it has not been measured.

**Closes when.** Session logs give tokens per minute for idle, conversation and heavy action, so the idle policy can be tuned.

## 13. Signing, notarization and updates

**Background.** The user journey assumes a notarized disk image and Sparkle updates. The current build is ad-hoc signed.

**Impact.** Without a Developer ID signature and notarization, macOS blocks the app for real users, and permissions reset whenever the signature changes.

**Closes when.** A Developer ID certificate is available and the release pipeline is set up.

## 14. Corrections to the Skydive research note

**Background.** The [media path](../research/skydive-media-path.md) review found that `docs/research/skydive.md` cites system card A.1 for audio and video reaching Terra, which A.1 does not say, calls an Uberti quote-post a reply, and gives a presenter a surname not in the source. The [teardown](../research/skydive-teardown.md) also showed that Skydive's server sends structured commands rather than text for the client to parse.

**Impact.** Research notes are the basis for design decisions; errors propagate.

**Closes when.** `docs/research/skydive.md` is corrected after the re-run research lands.
