# How audio and video reach the Skydive model

[Open Skydive](../../README.md) · [How Skydive works](skydive.md) · [Inside the Mac app](skydive-teardown.md) · [Self-hosted omni models](self-hosted-omni-models.md) · [Real-time experiments](realtime-experiments.md)

**December 15, 2026 · Official sources, staff and press statements, public API docs, and static app analysis · macOS**

**Audio: yes, native audio tokens. Desktop video: a continuous WebRTC stream on the wire, consumed by the model as a sequence of pictures.** Microphone audio enters the acting model as audio tokens, with no transcript in between. The desktop is not sent as screenshots on request. The Mac app keeps a WebRTC session open and streams its own H.264 desktop video and an Opus audio track to an OpenAI "Transceiver". It gets actions back over a data channel as **structured command updates that stream in phases** (`begin` → `delta` → `ready`) while the model is still generating. On the server, video appears to be consumed **one timestamped picture at a time**, injected into a running inference loop. OpenAI says "audio tokens" and "audio and images". It never says "video tokens". None of this is available through a public API.

| Part of the answer | Confidence | Basis |
| --- | --- | --- |
| Speech enters the model as audio tokens, not text | **High** | Documented by OpenAI. Consistent with a raw Opus track in the app and no client speech recognition |
| The desktop streams continuously, including while actions run | **High** | Documented; WebRTC attributed to Justin Uberti; H.264 over WebRTC observed in the app |
| Media becomes tokens on OpenAI's servers, not on the Mac | **High** | Inferred: no ML runtime or tokenizer in the app, and the engine reports embedding counts back |
| The model sees video as discrete pictures, each with a text time header | **Medium** | Inferred from engine telemetry names and the frame-header template. OpenAI's wording ("images") fits |
| Actions return as server-parsed, phased command updates tied to the frame they were based on | **High** | Observed in the app's `skydive_v1` decoder types |
| One uninterrupted decode, rather than a new request per picture on a persistent session | **Unknown** | The evidence fits both |
| A public API offers this path | **No** | Documented: public Terra has no audio or video input and no Live or Realtime endpoint. No Skydive API exists |

## How to read the evidence

- **Documented**: an official OpenAI page, doc, system card or the official broadcast.
- **Attributed**: a named OpenAI employee's public statement, or a journalist's first-hand account.
- **Observed**: seen in the installed app files with `strings`, `nm`, `otool`, `codesign` or Swift reflection metadata. Analysis was static and read-only, and no traffic was captured. A string shows that something exists, not when it runs or with which values.
- **Inferred**: our reasoning. **Unknown**: no source settles it.

**Broadcast quotes are weaker than other Documented rows.** No official transcript exists. Quotes come from YouTube's automatic English captions, downloaded once during the first sweep. A second check could not fetch the caption track again (the endpoint returned empty), so those quotes are **not independently re-verified**. The captions render Skydive as "Skyvern" and give "6.4 Terra" at 20:51, almost certainly 6.1. Speakers use first names: Ryan, Tomer (safety team), Hanson. The video description lists Ryan Hileman among the presenters.

App files: `/Applications/ChatGPT.app/Contents/Resources/Skydive.app`, bundle `com.openai.sky.dive`, version 26.1213.1002518, inside ChatGPT 26.1212.21740. Unless noted, strings come from `Contents/MacOS/Skydive`. The full static analysis is in [Inside the Mac app][teardown].

## What OpenAI and its staff say

| Claim | Level | Source |
| --- | --- | --- |
| "When talking out loud to Skydive, your voice goes straight into the model as a stream of audio tokens." | Documented | [Meet Skydive, *How we built this*][build] |
| "Skydive instead sends a live video feed of the entire desktop so the model can see the screen continuously, including while actions are running." | Documented | [Meet Skydive][build] |
| "We optimized our inference stack to stream real-time audio and images to the model as fast as possible" | Documented | [Meet Skydive][build] |
| Streaming updates "grant the model understanding of the passage of time" | Documented | [Meet Skydive][build]. The mechanism is not described |
| "In voice mode, Skydive sees live video of your screen and hears audio from your microphone in real time. It can start clicking, typing, or scrolling while you’re still talking." | Documented | [ChatGPT Learn][learn] |
| "the model is getting native audio directly into the frontier model, interleave[d] with the thinking. It's also getting a stream of video from the computer desktop, interleaved with the thinking [and] the audio." | Documented, captions not re-verified | [Broadcast 05:38–05:58][audio], Ryan |
| "Every time it clicks, it has to look at the screen and think about what it's seeing" | Documented, captions not re-verified | [Broadcast 06:49][click], Ryan |
| "You have a continuous stream of video, you're talking to the model, the computer is taking actions, and we don't have those natural break points anymore." | Documented, captions not re-verified | [Broadcast 17:29–17:40][checks], Tomer |
| The first safety stage is "a probe ... that can look at the model's internal activations", escalating flagged actions to a second reasoning system | Documented, captions not re-verified | [Broadcast 18:00][probe]. The [system card §10.4][card] separately says safeguards run "synchronously, so checks can intervene before a flagged response or action proceeds" |
| "SkyDive is based on the 6.1 Terra model" | Documented, captions not re-verified | [Broadcast 19:21][evals], Hanson. The [AINews recap][ainews] independently reports "based on 6.1 Terra" |
| Skydive "can receive new video, think, receive audio from the microphone, and take action, all interchangeably in the same model at the same time." | Attributed | [Engadget][engadget], Ari Weinstein at a press prebriefing |
| Desktop video transport: "it's WebRTC" | Attributed | [Justin Uberti][uberti], a quote post of a [question][question] that also asked about on-device inference. He did not answer that part |
| The system is "quite novel under the hood in order to allow these speeds" and uses "the model we serve under the name Terra" | Attributed | Thibault Sottiaux, quoted by VentureBeat (read through [The Overspill's excerpt][overspill]) and [The Deep View][deepview] |
| Safeguards "protect against every token Skydive puts out" | Attributed | Weinstein in [The Deep View][deepview] |
| Asked why Skydive doesn't answer by voice: "it's a v1" | Attributed | [Uberti][v1] |
| Asked for more technical details: "perhaps @HCornflower can do some spelunking" | Attributed | [Uberti][spelunk]. No further disclosure exists yet |

**Not disclosed by OpenAI or its staff:** codec, resolution, frame rate, where media becomes tokens, how fresh frames enter a generation in progress, audio-video alignment, and the action format. A [codec question][codecq] under Uberti's WebRTC post and HN questions on [frame rate][hnfps] and compression got no staff reply. The 1,205-comment [HN thread][hn] has no technical staff answers.

**Commentary, not OpenAI wording.** "Continuous-streaming model" comes from [Lucas Beyer][beyer] and the [AINews recap][ainews], both crediting the livestream. The captions do not contain the phrase. Per-frame KV-cache updates, persistent per-user sessions and video diffs are third-party speculation ([example][mikelt]).

## The media path, hop by hop

```text
Mac (Skydive.app)                                   OpenAI
ScreenCaptureKit ─► VideoToolbox H.264 ──┐
mic (+ optional system audio) ─► 48 kHz ─┼─ WebRTC ─► "Transceiver" ─► engine: frame queue ─► inject
                       PCM ─► Opus ──────┘  (DTLS/SRTP)                picture embeddings + text header
                                                                       audio embeddings
data channel "skydive_v1" (JSON) ◄────────────────────────────────── Terra-based decode (speculative)
  computer.commands  {op: begin|delta|ready|cancelled,                 server parses command text,
                      input_video_capture_ntp_ms, command, preview}    safety probe gates output
  ─► freshness / quiet-period / review gates ─► CGEvent / IOHID
  ─► computer.command.results ─► queued "for the next picture"
```

| Hop | What happens | Level |
| --- | --- | --- |
| 1. Capture | ScreenCaptureKit; configurable fps; mic plus optional system audio | Observed |
| 2. Encode | H.264 in the app with VideoToolbox; Opus audio from 48 kHz PCM | Observed (negotiation, types) / Inferred (call chain) |
| 3. Transport | WebRTC (LiveKit's libwebrtc build), SDP offer over HTTP to `chatgpt.com/realtime/sd`, `skydive_v1` data channel | Attributed + Observed |
| 4. Tokenization | On OpenAI's servers; Transceiver versus model worker unknown | Inferred |
| 5. Inference loop | Pictures queued and injected with a text header; queued input rides with the next picture | Inferred from observed names |
| 6. Alignment | NTP capture time per frame; server receipts give each input a token position | Observed |
| 7. Actions | Server-parsed command updates in picture coordinates, streamed in phases, gated on the client | Observed |

### 1. Capture

| Finding | Level | Evidence |
| --- | --- | --- |
| The display is captured with ScreenCaptureKit, with frame interval, pixel format and queue depth set | Observed | Links `ScreenCaptureKit.framework`. Selectors `setMinimumFrameInterval:`, `setQueueDepth:`, `setPixelFormat:`, `setShowsCursor:`, `initWithDisplay:excludingWindows:` |
| Frame rate is a setting: fixed, or matched to the display up to a cap | Observed | `_fps`, `_configuredFPSCap`, `Capture Frame Rate`, `Fixed Frame Rate`, `Match Display (up to ` |
| Settings decide whether the pointer is drawn into the model's video and whether the model sees Skydive's own UI | Observed | `Draw an arrow at the Mac pointer position in the video sent to the model.`, `_includeSkydiveUI` |
| With several displays, the model sees a composite: a large view that follows the mouse, plus thumbnails | Observed | Model-facing text: `The large view follows the mouse by default.`, `Thumbnails may be stale or gray.` |
| System audio can be captured and mixed in, excluding Skydive's own audio | Observed (capability) / Unknown (default, and whether it reaches the model) | `setCapturesAudio:`, `setExcludesCurrentProcessAudio:`, `skydive.sendSystemAudio`, `DesktopCapture.ScreenAudioMixer`. The permission label "Screen & System Audio Recording" is macOS's generic name and proves nothing about audio |
| No client speech detection gates the audio sent upstream. Local level analysis only animates the voice orb | Observed (parameters) / Inferred (scope) | `BlossomTiming.Parameter {…speakingThreshold, idleThreshold…}`; see [teardown §2][teardown] |
| Official docs mention only the microphone: it "can only hear audio when it’s on and in listening mode" | Documented | [Help article][help] |
| Default fps, resolution and bitrate | Unknown | Only setting names appear |

Press accounts show Skydive acting on voices in a video call. [MacStories][macstories] ran its demo "over a Google Meet call" while "on speaker", which points to speaker sound reaching the mic, not system audio. [ThursdAI][thursdai] reports Skydive transcribing one host while catching another's filler words. Neither settles the capture route (Attributed, weakened).

### 2. Encode

| Finding | Level | Evidence |
| --- | --- | --- |
| The WebRTC session negotiates H.264 video and Opus audio | Observed | `Cannot negotiate Opus and H.264.` among the Transceiver errors; imports of `LKRTCVideoEncoderH264`. No VP8, VP9 or AV1 negotiation strings |
| The app encodes the desktop itself with low-latency hardware VideoToolbox and passes pre-encoded Annex B frames to WebRTC | Inferred, strongly supported | `SkydiveTransceiver.ExternalScreenEncoder`, `WarmupPicture`; imports `kVTVideoEncoderSpecification_EnableLowLatencyRateControl`, `kVTCompressionPropertyKey_RealTime`, `kVTEncodeFrameOptionKey_ForceKeyFrame`; `H.264 frame is not Annex B.` |
| Audio enters WebRTC through a custom audio device fed 48 kHz stereo PCM by the app | Observed | `SkydiveTransceiver.DirectAudioDevice` conforming to `LKRTCAudioDevice`; `Skydive audio requires 48 kHz stereo PCM.` |
| The audio device can be created with voice processing bypassed | Observed (selector) / Unknown (value) | `initWithAudioDeviceModuleType:bypassVoiceProcessing:encoderFactory:…`. Skydive never plays speech, so echo cancellation is not needed |
| Opus packet length and audio window | Unknown | Names only: `_opusPacketMilliseconds`, `_audioWindowSeconds` |

OpenAI told MacStories it "optimized Skydive’s video streaming to have minimal impact on battery life" (Attributed). HEVC and JPEG paths in the binary belong to remote-Mac playback and recording, not the model stream.

### 3. Transport

| Finding | Level | Evidence |
| --- | --- | --- |
| WebRTC | Attributed + Observed | [Uberti][uberti]; the app links `LiveKitWebRTC.framework` (`io.livekit.LiveKitWebRTC`), LiveKit's prebuilt libwebrtc. No LiveKit Room, participant or signal-client strings, so it is not the LiveKit SDK or service |
| Signaling posts an SDP offer to a "Transceiver" at a private endpoint, not the public Realtime API | Observed | `https+skydive-v1://chatgpt.com/realtime/sd`; `Transceiver rejected the WebRTC offer (HTTP `; `Skydive session.created did not match the WebRTC answer.`; `Cannot create the Transceiver data channel.` Zero hits for `v1/realtime`, `realtime/calls`, `conversation.item.create`, `input_audio_buffer`, `response.steer`, `response.create`, `gpt-realtime`, `gpt-live` |
| A pre-negotiated ("reserved") answer is cached and reused at session start | Observed | `Used the reserved WebRTC answer.`; `Reserved WebRTC channel did not open. Trying a regular offer.`; table `rtc_reservation` |
| The engine is resolved and cached during setup | Observed | `engine_selection_ms`, `PrimaryDotCache`, `https://chatgpt.com/backend-api/tbo/primary` |
| Usage is checked "when it connects and about once a minute after that"; the waveform ends "the voice connection" | Documented | [Help][help], [Learn][learn] |
| Other backends exist, including a WebSocket path | Observed (names) / Unknown (role) | `SKYDIVE_SESSION_BACKEND_{DRIVER, TRANSCEIVER_APP, TRANSCEIVER_NATIVE}`, `webSocketMediaHistory` |

**Context, not confirmed for Skydive.** OpenAI's [voice infrastructure post][voice] describes a Go/Pion transceiver that terminates WebRTC and "converts media and events into simpler internal protocols for model inference". The [GPT-Live post][gptlive] describes "streaming media all the way to the model through a new stateful inference system". The app's "Transceiver" naming matches.

### 4. Tokenization

**Inferred, high confidence: on OpenAI's servers.** The app links no CoreML, MLCompute or ONNX runtime, and its only tokenizer strings belong to SQLite full-text search. The engine reports `n_input_embeddings` and per-frame input-token totals back (`Input tokens reported by inference across completed frames.`). Whether H.264 and Opus are decoded and embedded at the Transceiver or on the model worker is **Unknown**.

OpenAI uses "tokens" only for audio. For the screen it says "video feed" and "images". **Context:** [GPT-6.3 Astra][astra] "can process sound directly as tokens" and "encode video frames together". No Skydive source says Terra uses that encoder. Public Terra lists "Unsupported modalities: audio, video" ([model page][api]), so the served Skydive model differs from API Terra at least in its audio front end (Inferred). Whether it is the same weights plus a front end, or a separately trained variant, is **Unknown**.

### 5. Inference loop

| Finding | Level | Evidence |
| --- | --- | --- |
| The engine receives each video frame, queues it, injects it, and polls for the next one | Inferred from observed names | One telemetry block: `input_frame_received_ts`, `input_frame_enqueued_ts`, `input_frame_injected_ts`, `frame_completed_ts`, `polling_for_input_frame_ms`, `n_input_embeddings`, `capture_to_first_accepted_token_ms` |
| Inference is accounted per "inference frame", with input tokens, output tokens and time to first token for each | Observed (labels) / Inferred (meaning) | `Frame input tokens`, `Frame output tokens`, `Mean time to first token across sampled inference frames.` |
| Typed text and action results wait for the next picture | Observed | `Input queued for the next picture.`, `Sending command feedback with the next picture.`, `Replaying submitted instructions with a new picture.` |
| A text header gives wall time, monotonic time, frame time, round trip, held modifiers and recently confirmed commands | Observed (template) / Unknown (which side renders it on the Transceiver path) | `Date: {date}`, `Time: {time}`, `Monotonic time: {monotonic_s}`, `Frame time: {frame_time}`, `Round-trip time: {rtt_s}`, `Held modifiers: {modifiers}`, `Confirmed commands:` |
| Speculative decoding, context compaction, reasoning tokens and steering interruptions are counted | Observed (names) | `speculation_step_count`, `extra_accepted_token_count`, `compaction_count`, `reasoning_token_count`, `steering_interruption_count` |
| Safety checks sit inside the loop: an activation probe on the acting model, then a reasoning reviewer | Documented / Observed | Broadcast 18:00, [system card §10.4][card]; events `computer.safety.started`, `computer.safety.finished` with outcomes `allowed`, `blocked`, `cancelled`, `unavailable` |
| Model speed is fixed per session ("Applies next time you stop Skydive") and billed per second: 50 credits a minute at Default, 500 at Fastest, including silent listening | Documented | [Learn][learn], [rate card][rate]. That this reflects a pinned, continuously running server session is Inferred. The 10× price does not prove a 10× resource cost |
| One continuous decode, or a new request per picture on a persistent session | Unknown | "Injected" suggests the former. `engine_request_start_ts` and per-frame time to first token fit either |

The text header is the most concrete answer to how the model gets a "sense of the passage of time": time is written as text next to each picture. Whether the engine also uses dedicated time tokens is **Unknown**.

### 6. Alignment

| Finding | Level | Evidence |
| --- | --- | --- |
| Each frame carries an estimated NTP capture time from the client clock plus the WebRTC frame timestamp | Observed | `estimated_video_capture_ntp_ms`, `capture_ntp_estimate_basis`, `client_wall_clock_and_webrtc_frame_time` |
| Each command names the capture time of the frame it was based on | Observed | `input_video_capture_ntp_ms` on `SkydiveAppEvent.Update` |
| The server returns receipts placing each input, and its attached audio, at a token position in context | Observed | `CREATE TABLE context_items (… start_pos INTEGER NOT NULL, … audio_input_sequence, receipt BLOB NOT NULL …)` |
| The client can tell the server to drop buffered audio | Observed | `{"type":"audio_clear"}` |
| The model can wait for an absolute client monotonic time it read from a header | Observed | `wait TIMESTAMP` grammar ([teardown §3][teardown]) |

How audio between two frames is ordered relative to the frame inside the context is **Unknown**.

### 7. Actions

**Correction to the first version of this note.** On the `skydive_v1` Transceiver path the Mac does not parse model text. The server parses it and sends **structured command updates**. Local text parsing (`streaming_parser`, `tokenCommand`) exists but probably serves the other backends (Inferred). Details: [teardown §2–3][teardown].

| Finding | Level | Evidence |
| --- | --- | --- |
| Actions arrive as `computer.commands` events on the JSON `skydive_v1` data channel, at most 64 KiB each | Observed | `computer.commands`, `computer.command.results`, `computer.input.nack`, `Skydive event exceeds 65,536 bytes.` |
| Each update has `op` (`begin`, `delta`, `ready`, `cancelled`), an `id`, `input_video_capture_ntp_ms`, a `command {body, kind, …}` and an optional `preview {at, style}` | Observed | Reflection fields of `SkydiveAppEvent.Update` |
| Typing and ink start on `delta`; clicks and keys run on `ready` | Observed | `LiveTyping`, `Invalid typing delta.`, `InkPreview` |
| The model's underlying language is line-based text in **picture coordinates**, the pixels of the frame it saw | Observed | `move X,Y [SPEED]`, `Use scrollDY or scrollDY,DX with integer pixels.`, `confirm MILLISECONDS X,Y`, `Absolute mouse coordinates must be within the picture.` |
| Execution uses CGEvent or IOHID, behind freshness checks, quiet periods after user input, a click countdown and a review gate | Observed | `CGEventPost`; `Skipped Skydive command: stale input context.`; `The pointer changed displays. Wait for a fresh picture.`; `A review is pending.` |
| User input wins: Skydive skips the rest of the reply, releases held keys and NACKs the server | Observed / Documented | `The rest of the affected reply was skipped…`; launch page: "Skydive will always prioritize user inputs over agent inputs" |
| No spoken output. Output is actions, on-screen text, drawings and labels | Attributed / Observed | Uberti "it's a v1"; no speech synthesis in the app ([teardown][teardown]) |

### Voice: two paths

An OpenAI employee on HN mentions using Skydive "combined with bidi voice" ([anx21][bidi], Attributed). The app keeps separate telemetry for `native_microphone_enabled_ms` and `bidi_listening_ms`, `bidi_voice_ms`, `bidi_server_close_count` (Observed). Our reading: "native microphone" is the audio-token stream into the acting model, and "bidi voice" is a separate bidirectional voice service, probably GPT-Live-like (Inferred). So the earlier claim that Skydive does not use a GPT-Live-style split is **weakened**: the acting model gets native audio, but a second voice service also exists alongside it.

For contrast, ChatGPT Voice gets screen context as an "appshot of your frontmost window" ([Learn][voicedoc], Documented), and the older Codex Computer Use path in the same app returns "a screenshot and accessibility tree" once per turn (Observed in `cua_node/lib/node_modules/@oai/sky/`).

## Corrections to earlier notes

- [skydive.md][skydive] cites [system card A.1][model] for audio and video reaching Terra. A.1 says only "voice or keyboard" and that Skydive can "see" the screen, and its robustness testing used "full screenshot trajectories". Cite the [launch article][build] instead.
- The first version of this note said the client parses text commands. On the v1 path the server parses them and streams phased updates (see §7).
- Uberti's "it's WebRTC" is a quote post, not a reply. "Safety lead" for Tomer is not in the source.
- "Listening counts even when silent" is billing. It does not prove audio is processed during silence (Inferred, weakened).
- OpenAI "may retain a transcript … if our safety checks flag a concern" ([launch][launch]). That proves retention, not a live parallel speech-to-text path.
- Weinstein's "no model choice" and "no on-device blackout zones" reach us through summaries of VentureBeat. Treat them as unverified.

## What remains unknown

1. Default capture fps, encode size, bitrate, keyframe interval and Opus packet length.
2. Whether the engine uses every frame or only the newest at each step (`polling_for_input_frame_ms` suggests polling for the latest).
3. What one "inference frame" is: a decode step, a token budget, or generation up to a command boundary.
4. Where H.264 and Opus are decoded and embedded, and with which encoder.
5. Whether the served model is API Terra plus an audio front end or a separately trained streaming variant.
6. How audio between frames is interleaved with pictures, and how WebRTC jitter-buffer catch-up affects model audio (an [unanswered question][jitter]).
7. Whether system audio is sent by default, and what "bidi voice" connects to.
8. Whether the desktop streams in typing-only sessions. Learn ties live video to voice mode.

A packet capture, or reading the `com.openai.sky.dive` defaults domain, would settle 1 and part of 7. We did neither.

## What public APIs allow today

No public API feeds a reasoning, computer-use model continuous encoded video plus native audio that it reads while generating.

| Need | Best public option | Gap |
| --- | --- | --- |
| Skydive itself | None. [OpenAIDevs][devs] mentions ChatGPT and Codex only | — |
| Native audio into Terra | None: Terra is "Input modalities: text, image", Live and Realtime "Not supported" ([model page][api]) | — |
| Native audio, OpenAI | [Astra audio][audiodoc]: recorded files up to 20 minutes, about 600 context tokens a minute. [gpt-realtime-2.1][rt21]: live audio, 128k context | Astra is not live. Realtime is a voice model, not Terra or Astra |
| Screen into a live OpenAI session | [Realtime][rtconv] `input_image` items via `conversation.item.create`. OpenAI: "Instead of treating an image like a live video stream, the system treats it more like adding a picture" ([launch][rtlaunch]). Sessions last at most 60 minutes | Discrete pictures, chosen and timed by the app |
| Full-duplex voice | [GPT-Live][live] over WebRTC, WebSocket or SIP | "The Live audio frontend does not accept images directly" ([delegation][delegate]) |
| Precise computer use | Terra or Astra [computer use][computer]: send task, execute `computer_call` actions, return a screenshot | Screenshot loop |
| New input during a generation | [Steering][steering] over a Responses WebSocket: "Acceptance means the input is queued", applied after the current output item. Our [gateway rejected it][experiments] | Item boundaries, not mid-decode |
| Cheap incremental staging | [WebSocket mode][wsmode]: `generate: false` warm-up, connection-local cache, 16 in-flight responses, 60-minute connections | Requests, not injection |
| Video files | [`video_read`][videodoc], Astra only: sampled JPEG/PNG frames plus audio clips, about 404 tokens per 768×432 frame | Not live |
| Live audio + frames, other vendors | [Gemini Live][gemini]: WSS, 16 kHz PCM, frames "max 1 frame per second", 70 tokens per frame at low resolution; audio+video sessions end after 2 minutes without context compression. [Qwen-Omni-Realtime][qwen]: WebRTC with an RTP video track (example sends 2 fps), 120-minute sessions, 240 s of video history | Pictures at 1–2 fps. Not reasoning computer-use models of Terra's class |
| Mid-decode injection | Only self-hosted. [MiniCPM-o 4.5][minicpm] (9B, Apache-2.0) interleaves audio and frames by time-division multiplexing and decides at 1 Hz whether to speak. See [Self-hosted omni models][selfhost] | Weak at desktop control; custom engine needed |

**Inferred.** OpenDive cannot reproduce Skydive's native audio-plus-video path into a reasoning acting model through any public API as of December 15, 2026. Every hosted option gives the model discrete pictures at 1–2 fps or on demand.

## Implications for OpenDive

Most of what makes Skydive feel continuous is **client-side and replicable**: capture, encode, warm-up, per-frame time headers, queued input, frame-tied commands and execution gates. What is not replicable is the server: native audio into a frontier acting model, frame injection into its decode, and an activation probe on it. The model boundary is narrower than "video in": one picture plus a header plus queued input per step, phased commands out.

**Recommended integration: copy Skydive's step contract, put the engine behind an interface, ship hosted first, keep a self-hosted engine as the faithful path.**

1. **Client loop (build now).** ScreenCaptureKit into a latest-frame slot, downscaled to a fixed model budget. One step = newest picture + header (wall time, monotonic time, frame time, round trip, held modifiers, confirmed commands, NACKs) + every input queued since the last step. Composite a large active view plus thumbnails for multiple displays. Change detection decides when a new step is worth sending.
2. **Command contract.** Keep Skydive's line grammar in picture coordinates. Internally convert it to phased updates (`begin`, `delta`, `ready`, `cancelled`), each carrying its frame ID and capture time. Move the visible cursor and type on `delta`. Click and press only on `ready`. Refuse stale commands (display, pointer display, overlay or user input changed since that frame) and report them in the next step. Keep quiet periods, a click countdown and user-input NACKs.
3. **Engine interface.** `submitStep(picture, header, queuedInputs, audioSince) → stream<CommandUpdate>`, plus `clearAudio`, `cancel`, `warm`. Whether parsing runs locally or on the server stays inside the engine, as it does in Skydive.
4. **Hosted engine (works today).** Terra over a Responses WebSocket, one chained request per step (`previous_response_id`), `generate: false` warm-up when the panel opens, the picture as a JPEG. Speech through local recognition, with Astra audio only where accuracy matters. Steer where the route allows it; otherwise cancel and resubmit. Local OCR and target revalidation cover the time between steps ([experiments §3][ocr]). Expect seconds per step, not Skydive's latency.
5. **Optional always-on perception.** A Gemini Live or Qwen-Omni WebRTC session at 1–2 fps can watch and listen continuously and hand precise steps to the acting engine. Worth a prototype, not the default: it adds a second model and a second vendor.
6. **Self-hosted engine (faithful path).** A server that keeps one session, accepts WebRTC H.264 and Opus, decodes the latest frame, appends picture and audio embeddings to the KV cache between decode steps, parses commands and streams phased updates back. This is the only route to native audio and video tokens in the acting model that we control. Today's candidates trade off: MiniCPM-o streams but acts poorly; the strong open computer-use models take no audio ([Self-hosted omni models][selfhost]).
7. **One protocol across engines.** Use Skydive-like event shapes (`commands`, `command.results`, `input.text.append`, `audio_clear`, `input.nack`) over a local socket for hosted mode and over a WebRTC data channel for self-hosted mode.

**What we cannot replicate:**

- Native audio into Terra, and frame injection into Terra's decode with speculative decoding tuned for it.
- A safety probe on the acting model's activations. Our review must be a separate pass over proposed commands.
- OpenAI's reserved sessions, engine routing and serving speed.
- Skydive's echo-cancellation bypass, since OpenDive speaks back.

[launch]: https://openai.com/index/meet-skydive/
[build]: https://openai.com/index/meet-skydive/#how-we-built-this
[learn]: https://learn.chatgpt.com/docs/features/skydive
[help]: https://help.openai.com/en/articles/20001745-using-skydive-on-your-mac
[voicedoc]: https://learn.chatgpt.com/docs/features/voice
[audio]: https://www.youtube.com/watch?v=suIHOhNhgao&t=338s
[click]: https://www.youtube.com/watch?v=suIHOhNhgao&t=409s
[checks]: https://www.youtube.com/watch?v=suIHOhNhgao&t=1049s
[probe]: https://www.youtube.com/watch?v=suIHOhNhgao&t=1080s
[evals]: https://www.youtube.com/watch?v=suIHOhNhgao&t=1155s
[engadget]: https://www.engadget.com/2345641/chatgpt-can-now-use-your-computer-while-you-tell-it-what-to-do/
[macstories]: https://www.macstories.net/stories/openais-skydive-redefines-computer-use-again/
[deepview]: https://www.thedeepview.com/articles/openai-s-skydive-shifts-how-we-interact-with-ai
[overspill]: https://theoverspill.blog/2026/12/15/openai-skydive-app-control-start-up-2806/
[ainews]: https://latent.space/p/ainews-template-substack-style-6ccd999f58f86e89/
[uberti]: https://x.com/juberti/status/2132623396823523543
[question]: https://x.com/ramkumarkoppu/status/2132616400846155832
[codecq]: https://x.com/ramkumarkoppu/status/2132626324955267369
[jitter]: https://x.com/winstondu/status/2132745979485147158
[v1]: https://x.com/juberti/status/2132623532249239588
[spelunk]: https://x.com/juberti/status/2132579628531491074
[beyer]: https://x.com/giffmana/status/2132564271552762253
[mikelt]: https://x.com/MikeLongTerm/status/2132640763041173955
[thursdai]: https://x.com/thursdai_pod/status/2132664539468493175
[devs]: https://x.com/OpenAIDevs/status/2132559140262416852
[hn]: https://news.ycombinator.com/item?id=50895017
[hnfps]: https://news.ycombinator.com/item?id=50896665
[bidi]: https://news.ycombinator.com/item?id=50895263
[rate]: https://help.openai.com/en/articles/12642688-chatgpt-rate-card-plus-and-pro-plans
[card]: https://deploymentsafety.openai.com/gpt-6-1-terra/skydive
[model]: https://deploymentsafety.openai.com/gpt-6-1-terra/gpt-6-1-terra.pdf#page=39
[voice]: https://openai.com/index/delivering-low-latency-voice-ai-at-scale/
[gptlive]: https://openai.com/index/continuous-voice-interaction-with-gpt-live/
[astra]: https://openai.com/index/introducing-gpt-6-3-astra/
[api]: https://developers.openai.com/api/docs/models/gpt-6.1-terra
[rt21]: https://developers.openai.com/api/docs/models/gpt-realtime-2.1
[rtconv]: https://developers.openai.com/api/docs/guides/realtime-conversations
[rtlaunch]: https://openai.com/index/introducing-gpt-realtime/
[computer]: https://developers.openai.com/api/docs/guides/tools-computer-use
[audiodoc]: https://developers.openai.com/api/docs/guides/audio-understanding
[videodoc]: https://developers.openai.com/api/docs/guides/tools-video-understanding
[steering]: https://developers.openai.com/api/docs/guides/steering
[wsmode]: https://developers.openai.com/api/docs/guides/websocket-mode
[live]: https://developers.openai.com/api/docs/guides/live
[delegate]: https://developers.openai.com/api/docs/guides/live-delegation#add-images-and-visual-context
[gemini]: https://aistudio.google.com/docs/live-api/capabilities
[qwen]: https://www.alibabacloud.com/help/en/model-studio/realtime
[minicpm]: https://huggingface.co/openbmb/MiniCPM-o-4_5
[skydive]: skydive.md
[teardown]: skydive-teardown.md
[selfhost]: self-hosted-omni-models.md
[experiments]: realtime-experiments.md#2-what-could-the-gateway-accept-during-a-session
[ocr]: realtime-experiments.md#3-can-local-perception-keep-up
