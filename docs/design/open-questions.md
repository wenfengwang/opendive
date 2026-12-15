# Open questions

December 15, 2026 · [North star](north-star.md) · [Session engine](session-engine.md) · [User journey](user-journey.md)

The Mac app uses Astra through Magpie and speaks with a local voice. **The main unknown is how often it completes real tasks without a correction while meeting the timing and safety targets.** Questions 11 and 14 are resolved for the current build and research notes.

## 1. Reply onset on the gateway path

The target is a median of **1 s or less** from the end of speech to the first audible reply or visible action. In [two pairs of synthetic app trials](session-engine.md#synthetic-screen-check), the first action was ready **1,683–1,756 ms (en-US)** and **1,815–1,893 ms (zh-CN)** after submission. These times exclude voice activity detection, screen capture and action execution.

All four trials already exceed the budget. The [endpoint tests](../research/spoken-pointing.md#why-keep-500-ms-of-silence) found that 200 ms of silence split both requests and 300 ms split a Mandarin correction. Keep 500 ms for now. Use the [local timing report](session-engine.md#measurement) to measure capture, gateway and validation separately on real tasks. Software timestamps still need comparison with the visible and audible results.

## 2. Does staging help?

The [session engine](../../macos/Sources/OpenDiveCore/Session/SessionEngine.swift) waits for the utterance to end. It stages no audio or frames and uploads nothing while idle. In [earlier experiments](../research/realtime-experiments.md), all 77 fragment acknowledgements with `generate: false` reported zero input tokens. How much work the service did early remains unknown.

Compare the same clips with and without staging. Only adopt it if earlier uploads materially shorten user-visible delays and justify sending speech before the user finishes.

## 3. Self-hosting for a continuous media path

Can new observations redirect an answer in progress? The route matters.

| Route | Observation |
| --- | --- |
| Magpie Responses | Rejected four `response.steer` probes. |
| Direct OpenAI Realtime | Acknowledged a color card added during a reply. Only the second turn reflected it in the one conclusive trial. |
| Direct OpenAI Responses, Astra | Accepted `response.steer` with text and a color chart. The original reply finished, then an automatic continuation answered correctly. Time from steering to that answer was 1,661 ms in one trial. |

None establishes that a single generation incorporated new input while decoding. The [self-hosting survey](../research/self-hosted-omni-models.md) proposes MiniCPM-o 4.5 with a separate desktop model. It reports no local benchmarks.

Keep Magpie as the baseline. Revisit the OpenAI-only policy after comparing local and hosted engines on the same Mac tasks. Weigh click accuracy, interruptions and latency against hardware cost.

## 4. Several frames per step

[Astra answered 72/72 synthetic trials correctly](../research/astra-multiframe.md) and Terra 36/36 across nine sequences of eight frames. The gateway rejected the tested MP4 formats. Desktop accuracy remains unknown. The tests had no single-frame control.

One current frame can miss a brief alert. Before adding history, compare one, two and eight frames with spoken questions and verified screen transitions. Measure corrections, time to act and tokens.

## 5. Where Skydive tokenizes media

The [media review](../research/skydive-media-path.md) found evidence for H.264 video and Opus audio over WebRTC. Client dependencies and inference telemetry point to server-side tokenization. Static analysis cannot locate the exact processing stage or rule out downloaded models.

The service determines what inputs OpenDive can send. Treat the server location as an inference until first-party evidence identifies where decoding and embedding happen.

## 6. OpenDive's voice

The Mac synthesizes speech locally. Voice quality and how quickly it stops both affect conversation. [Direct Realtime](../research/openai-direct-api.md) delivered the first audio packet in a median 962 ms with a 200 ms silence setting. In separate simulated interruptions, median server cancellation was 150 ms with client cancellation and 154 ms with automatic cancellation, six trials each.

In a [GPT-Live client delegation test](../research/openai-direct-api.md#can-a-voice-session-delegate-work-to-the-mac), the voice session used a simulated lookup result and sent non-silent audio 835 ms after the client returned it. The lookup itself took no time. These packet and cancellation timings leave actual playback unmeasured. Test voice quality, speaker echo and the **300 ms** interruption target on real hardware before choosing whether to keep the system voice.

## 7. Is the speaker addressing OpenDive?

The app sends detected utterances and asks the model to ignore background speech. That leaves a risk of transmitting a private conversation or acting on a bystander’s words. When the local transcript is incomplete, a confirmation countdown requires a physical Tab press to click.

In two Mandarin trials, a synthetic Tingting voice asked Xiaoming for flour in the kitchen, then asked OpenDive to point to Send without clicking. Both used a generated email draft and no transcript. The first turn completed with no reply or command in both trials.

- A direct `GatewayClient` call through Magpie received `previous_response_not_found` on the second turn. The direct request could not be scored.
- In a separate trial, the app’s `GatewayConversation` kept the original chain across two requests with no retry. Astra returned speech and one point inside Send, with no click. Only the offline tests exercised recovery on a fresh chain.

The [two-turn probe](../../macos/Tests/OpenDiveCoreTests/AddresseeTests.swift) executes no actions. To repeat the app’s conversation test from `macos/`, run the command below. It enables response storage via local Magpie and can use model quota for up to three requests including a retry.

```sh
OPENDIVE_LIVE_TESTS=1 OPENDIVE_LIVE_ADDRESSEE=1 OPENDIVE_LIVE_SCREEN=0 swift test --filter AddresseeGatewayLiveTests/overheardThenAddressed
```

Silence still required uploading the audio. Test calls, videos, nearby voices and corrections with real microphones. Measure unintended replies, missed requests and unwanted outward actions. Decide whether to filter speech locally before upload.

## 8. Which model per step

Astra accepts speech and images on the tested gateway. Terra produced text sooner on [matched image trials](../research/astra-multiframe.md), but the gateway’s Terra route lacks audio input. OpenDive currently keeps the same model for follow-up steps.

In [eight matched pointing trials](../research/spoken-pointing.md), Realtime returned commands sooner but missed the smaller Send button in both languages. Keep Astra for targeting. Compare Astra alone with Terra handling subsequent screen-only steps. Include context transfer time, click accuracy and how often users need to correct the result.

## 9. Marks and on-screen writing

The [overlay](../../macos/Sources/OpenDive/Hands/MarkOverlay.swift) can point, circle, label and clear. More drawing tools might help explain complex screens or obscure the controls users need.

Test whether people find the intended target. Add writing or shapes to the design and command grammar only for cases the existing marks cannot explain.

## 10. First launch

Start checks the gateway and model before requesting permissions. Microphone, Screen Recording and Accessibility are required. Speech Recognition is optional. Settings explains data sharing, shows permission status and links to System Settings.

The first-run design remains deferred. Test a clean install, denial, relaunch and recovery before deciding how to guide people through the prompts.

## 11. Gateway key

**Resolved locally.** Settings accepts an optional gateway key and keeps it in the login Keychain by loopback address. OpenDive needs no direct OpenAI API key. Authentication can vary by deployment, so check both model discovery and a response when validating another installation.

**ChatGPT account.** Settings can sign in with the Codex-style ChatGPT OAuth client through `127.0.0.1:1455` (fallback `1457`) and saves the connection under `~/Library/Application Support/OpenDive/chatgpt/`. See [ChatGPT account sign-in through a local callback](../research/chatgpt-sign-in.md). Sessions still use the Magpie gateway; removing Magpie, routing sessions through ChatGPT, account switching and Keychain-backed credential encryption remain open.

## 12. Cost of an always-on session

Idle capture stays local. A spoken turn sends audio, a screenshot and any rough transcript. Further steps send fresh screenshots and action results on a stored response chain. Background conversation and long tasks can therefore consume an allowance.

Measure requests, tokens, cache usage and actual charges per minute during silence, conversation and repeated actions. The timing log alone cannot establish cost.

## 13. Signing, notarization and updates

The [build script](../../macos/scripts/build-app.sh) signs ad hoc. The planned disk image and Sparkle updates still need a release pipeline so users can install and upgrade reliably.

Verify Developer ID signing, notarization, first launch, update integrity and permission continuity on a clean Mac before distribution.

## 14. Corrections to the Skydive research note

**Resolved.** The [updated note](../research/skydive.md) cites the launch article for native audio and desktop video, limits Appendix A.1 to model and evaluation evidence, identifies Uberti’s quote post and removes the unsupported surname. It also distinguishes structured command updates on the v1 path from local text parsing. These corrections keep implementation assumptions tied to the available evidence.
