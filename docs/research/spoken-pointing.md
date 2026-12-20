# How quickly can a spoken request point to the right button?

December 15, 2026 · [Session engine](../design/session-engine.md) · [Direct API experiments](openai-direct-api.md) · [Open questions](../design/open-questions.md)

**Keep Astra for desktop targeting.** In eight synthetic trials, Realtime returned a complete point sooner on every matched request but missed both small targets. Astra hit all four targets. Neither route delivered a correct point within a second of the last voiced block when we included the 500 ms endpoint delay. These are individual observations, with only one trial per layout, route and language.

## Matched screen and spoken requests

We used a 1,280 × 800 generated email draft, the same [OpenDive instructions](../../macos/Sources/OpenDiveCore/Session/Persona.swift) and a blank transcript. The two macOS voices spoke “Point to the Send button on screen. Don't click anything.” (Samantha) and the Chinese equivalent of “Please point to the Send button on the screen. Don't click.” (Tingting). The screen and voice were synthetic. No tools, mouse events or audio playback were enabled in the probes.

The first image had a 100 × 40 px blue Send button near the top right. The second placed a 64 × 32 px Send button near the lower left with a gray Save button 12 px to its right. On the 0–1000 command grid the first button was centered at about (898, 100). The second occupied **100 ≤ x < 150, 880 ≤ y < 920**. We counted a hit only for a single point on Send and no other commands.

| Screen and voice | Route | First text (ms) | Point ready (ms) | Point on grid | Result |
| --- | --- | ---: | ---: | --- | --- |
| Large, English | Astra | 1,810 | 1,810 | 898, 100 | Hit |
| Large, English | Realtime | 749 | 799 | 923, 83 | Hit |
| Large, Mandarin | Astra | 1,694 | 1,694 | 898, 100 | Hit |
| Large, Mandarin | Realtime | 729 | 782 | 934, 102 | Hit |
| Small, English | Astra | 2,234 | 2,235 | 125, 900 | Hit |
| Small, English | Realtime | 642 | 694 | 108, 877 | Miss |
| Small, Mandarin | Astra | 2,193 | 2,193 | 125, 900 | Hit |
| Small, Mandarin | Realtime | 1,039 | 1,084 | 150, 700 | Miss |

The small English miss was 2.4 px above the top edge. The Mandarin miss was 144 px above it. Size, position and neighboring content all changed together. We cannot tell which change mattered or estimate general accuracy.

## Timing boundaries

We timed each route from submitting a finished turn to receiving a complete command line. A final line without a newline required response completion. We checked the rest of the response for extra commands. Interleaving the routes and reversing their initial order on the second layout reduced ordering bias.

- **Astra** used `codex/gpt-6.3-astra` over Magpie HTTP with low reasoning effort, requested priority, auto image detail, a complete 16 kHz WAV with a 150 ms tail and stored responses. The clock started before request serialization. The response-created event and first text arrived together to the nearest millisecond in these four trials. Separate text probes requesting `none` or `minimal` both reported `low`.
- **Realtime** used a fresh direct `gpt-realtime-2.1` WebSocket for each trial. We streamed 24 kHz mono PCM16 in real time in 20 ms chunks with automatic endpoint detection off. We committed the audio, sent the screenshot and requested text only. The clock started just before commit, 501–502 ms after the last 10 ms block at or above −40 dBFS RMS. The response-created event arrived in 91–103 ms.

Realtime processed audio before the timing window. Astra received all of it at submission. Transport, model, service settings and input handling differ. These numbers compare the two arrangements. They cannot isolate the gateway overhead or show how fast a real display would change. Connection setup, screen capture, validation and drawing are outside the measurement.

## Does lower image detail get a point ready sooner?

In a separate Astra trial, `low` was faster in three of four matched pairs. Median time from submission to a correct point was **2,214 ms** at `low` and **3,013 ms** at `auto`. Every response had one point at (125, 900), no other commands and no function calls. Even the fastest point took 1,704 ms before adding endpoint detection, capture or drawing.

We sent eight independent first turns through one local Magpie client, in the order below. Each pair used the same 1,280 × 800 JPEG with the small Send next to Save, the same generated WAV and a blank transcript. Only the image detail changed within each pair. We varied the synthetic time header between pairs, reversed the order for each language and kept OpenDive’s instructions, low reasoning effort and requested priority. Timing started before serialization. A point needed a complete line, and the full response had to pass the [small target check](../../macos/Tests/OpenDiveCoreTests/GatewayLiveTests.swift).

| Trial | Voice | Detail | First text (ms) | Point ready (ms) | Completed (ms) | Input tokens |
| ---: | --- | --- | ---: | ---: | ---: | ---: |
| 1 | en | auto | 2,082 | 2,083 | 2,231 | 6,465 |
| 2 | en | low | 2,246 | 2,247 | 2,514 | 5,457 |
| 3 | zh | low | 2,381 | 2,404 | 2,876 | 5,473 |
| 4 | zh | auto | 2,632 | 2,632 | 2,842 | 6,481 |
| 5 | en | low | 2,113 | 2,181 | 2,755 | 5,457 |
| 6 | en | auto | 3,392 | 3,394 | 3,422 | 6,465 |
| 7 | zh | auto | 4,827 | 4,828 | 5,110 | 6,481 |
| 8 | zh | low | 1,532 | 1,704 | 1,939 | 5,473 |

The paired differences in point time (`low` minus `auto`) were +165, −228, −1,212 and −3,125 ms. The median paired reduction was **720 ms**. We calculated differences before rounding. Each request reported 3,456 cached tokens. Lower detail saved 1,008 input tokens per request.

**Keep auto for now.** The timing differences varied widely on a single repeated layout. Earlier [grid trials](../../macos/Sources/OpenDiveCore/Gateway/GatewayClient.swift) found an 11 px miss at low detail. Test more layouts, especially small text and tightly spaced controls, before changing the default.

Run the [paired probe](../../macos/Tests/OpenDiveCoreTests/PointLatencyTests.swift) from `macos/` with the default local Magpie gateway. It uses stored responses and can consume model quota. It generates the image and speech locally, plays no sound and executes no actions.

```sh
OPENDIVE_LIVE_TESTS=1 OPENDIVE_LIVE_DETAIL=1 OPENDIVE_LIVE_SCREEN=0 swift test --filter PointLatencyGatewayLiveTests/compareImageDetail
```

## Why keep 500 ms of silence?

We also replayed 16 kHz speech through the Mac microphone pipeline, detector and recorder offline. In these tests we timed detection from the last sample at or above −60 dBFS by magnitude. This reference differs from the 10 ms blocks above. A turn count above one means a single request was split.

| End silence (ms) | Point delay, English / Mandarin (ms) | Point turns, EN / ZH | Spoken correction turns, EN / ZH | First inserted pause that split either clip (ms) |
| ---: | --- | --- | --- | ---: |
| 500 | 501 / 505 | 1 / 1 | 1 / 1 | 550 |
| 400 | 401 / 405 | 1 / 1 | 1 / 1 | 450 |
| 300 | 301 / 305 | 1 / 1 | 1 / 3 | 350 |
| 200 | 201 / 205 | 2 / 2 | 2 / 3 | 250 |

The correction changed a request to open Notes into one to open Calendar. We separately inserted 150, 250, 350, 450 and 550 ms gaps between clips. The 400 ms setting saved 100 ms on these two voices but split a 450 ms pause. Before changing the default, measure real speakers, room noise, interruptions and how often a correction arrives after an action.

## Repeat the local checks

From `macos/`, the first command uses installed system voices to render files without microphone, playback or network access. The second uses the configured gateway and can consume model allowance. It always uses the generated small target and supplies no transcript. It does not call the direct API.

```sh
OPENDIVE_VOICE_TESTS=1 swift test --skip GatewayLive --filter VoiceEndpointTests
OPENDIVE_LIVE_TESTS=1 swift test --filter GatewayLiveTests/pointsToSmallSendWithoutTranscript
```

The direct comparison was a separate research probe. The app still sends turns through Magpie after the user finishes speaking.
