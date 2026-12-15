# Inside the Skydive Mac app

[Open Skydive](../../README.md) · [How Skydive works](skydive.md) · [Media path](skydive-media-path.md) · [Working alongside Skydive](skydive-ux.md) · [Session engine](../design/session-engine.md)

**December 15, 2026 · Static teardown of Skydive 26.1213.1002518 · macOS**

**Skydive is a thin, very fast client wrapped around a server-side model loop. The server does the parsing as well as the thinking.** On the `skydive_v1` protocol the Mac does not receive model text to parse. It receives **structured command updates that stream in phases** (`begin` → `delta` → `ready`, or `cancelled`), each tied to the capture time of the video frame that informed it. The client's job is to execute those commands safely against a desktop that keeps moving. It applies freshness checks, quiet periods after human input, a click countdown, a safety-review gate and a display-switch fence.

Five things matter most for OpenDive:

1. **Latency is hidden before the user finishes asking.** A pre-negotiated WebRTC answer is cached on disk, encrypted, and reused at session start. A warm-up picture is encoded and sent early. Video and the connection are prepared as soon as the composer opens. Typing starts while text is still streaming. Sleeps are credited with time already spent on the round trip.
2. **Time is explicit on both sides.** Every frame carries an NTP capture estimate. Every command carries the capture time it was based on. The model can `wait` for an absolute *client monotonic* timestamp that it reads from the frame header.
3. **Human input always wins, then must be re-observed.** Physical input opens an interruption boundary. Skydive skips the rest of the reply, releases every held key and button, sends a NACK to the server and requires a fresh picture before acting again.
4. **Risky clicks get a countdown, not a dialog.** `confirm MILLISECONDS X,Y` shows a pending click with a timer. When the timer runs out, the click happens. Tab sends it immediately, and the model can withdraw it with `confirm cancel`. Separately, a server-side safety check can hold an action (`computer.safety.started/finished`).
5. **Skydive never speaks.** There is no speech synthesis anywhere in the app. It answers with on-screen labels, platters and ink. The microphone goes up as raw audio, and the voice orb's speech detection only drives the animation.

## How to read the evidence

- **OBSERVED** means we saw it in the installed files: a string, a Swift type or field name recovered from reflection metadata, an imported symbol, an entitlement, a plist or a shader source. File paths are given once per section.
- **INFERRED** is our reasoning from observed names. Names show what exists. They do not show when code runs or with which values.
- **UNKNOWN** means static analysis did not settle it.

Method: strings, `otool -L`, `nm -u`, `codesign -d --entitlements`, `plutil`, `assetutil`, a parser for Swift `__swift5_fieldmd` reflection records (type → field names and types), and targeted `llvm-objdump` reads of a few settings readers. Nothing was launched, attached to, modified or sent over the network. No credentials or user data were read. The previous research in [skydive-media-path.md](skydive-media-path.md) is assumed. This note corrects it where needed.

Binaries: `Skydive.app/Contents/MacOS/Skydive` (18 MB, arm64, Swift, hardened runtime), `SharedSupport/SkydiveHelper.app`, `Frameworks/LiveKitWebRTC.framework` (`io.livekit.LiveKitWebRTC`), resource bundles `Skydive_Skydive.bundle` and `Package_SkyPermissions.bundle`, and ChatGPT's `native/sky.node` plus `cua_node/.../@oai/{sky,cua}`. Unless noted, evidence comes from the main `Skydive` binary.

## 1. Processes, helper and session lifecycle

### Process layout

| Component | What it does | Level | Evidence |
| --- | --- | --- | --- |
| `Skydive.app` (`com.openai.sky.dive`) | The whole client: capture, encode, WebRTC, input, overlays, composer, local stores | OBSERVED | Info.plist. Entitlements: app group `2DC432GLL2.com.openai.sky.Skydive`, `automation.apple-events`, `device.audio-input`. **No `app-sandbox`** |
| `SkydiveHelper.app` (`com.openai.sky.dive.agent`) | Sandboxed `LSUIElement` login agent that owns the global shortcut and launches Skydive when it is pressed | OBSERVED | `Library/LaunchAgents/SkydiveHelper.plist`: `MachServices {com.openai.sky.dive.agent}`, `RunAtLoad`, `KeepAlive {SuccessfulExit: false}`. Helper entitlement `app-sandbox` only |
| Helper XPC | `NSXPCListener` on the Mach service. Protocols `SkydiveShortcutAgent` / `SkydiveShortcutClient`; selectors `register:reply:`, `helloWithPath:reply:`, `retireWithReply:`, `shortcutWithShow:`; Carbon `RegisterEventHotKey` | OBSERVED | Helper strings: `CarbonHotKey`, `GlobalShortcut`, `HelperLoginLaunch`, `AgentInstallation`, `setCodeSigningRequirement:` |
| Helper → app trust | Connection pinned with a code requirement on team `2DC432GLL2` | OBSERVED | `anchor apple generic and identifier "` … `certificate leaf[subject.OU] = "2DC432GLL2"` |
| Settings | The Settings UI lives in ChatGPT/Codex. Skydive serves setting descriptors over a local socket | OBSERVED | `SKYDIVE_SETTINGS_SOCKET`, `SKYDIVE_SETTINGS_TOKEN`, `codex://settings/native-companion`, type `CoreSetting.Kind {toggle, choice, slider, text, action, info}` |
| Sign-in | ChatGPT login goes through the bundled Codex `app-server` | OBSERVED | `codex app-server rejected `, `Could not locate the Codex helper in Codex or ChatGPT.` |
| `sky.node` (ChatGPT) | The older Codex Computer Use native module (PiP stack, overlays, monitors). It is not the Skydive client | OBSERVED / INFERRED | `PIPStackController`, `RemoteHostedPIPContentAttachment`, no WebRTC or capture imports |

**INFERRED.** The helper exists so that the shortcut works when Skydive is not running and can survive quitting (`When enabled, Skydive Helper keeps the shortcut after you quit.`). Skydive also *borrows* conflicting system shortcuts and returns them later: `skydive.borrowedSpotlightShortcut`, `skydive.borrowedPreviousInputSourceShortcut`, `Skydive will return the shortcut when you quit, change it, or clear it.` It checks Raycast and Claude Desktop hotkey configs for conflicts (`raycastGlobalHotkey`, `Library/Application Support/Claude/claude_desktop_config.json`, `quickEntryShortcut`).

### Session states

Recovered enum cases (OBSERVED, Swift reflection):

| Type | Cases |
| --- | --- |
| `TransceiverPeer.State` | `open`, `appStarting`, `appReady`, `closing`, `failed`, `transportFailed`, `closed` |
| `SessionStartup.Opening` | `pending(submission, mode, superseded)`, `submitted(submission, mode, sentFrame)`, `waiting`, `finished` |
| `DesktopVideo.PictureMode` | `live`, `warmupIdle`, `warmupRequested`, `warmupEncoding`, `warmupSent` |
| `ComposerState.Work.Execution` | `inactive`, `paused`, `executing` |
| `ComposerDockState` | `hidden`, `idle`, `running` |
| `NativeMicStatus` | `off`, `starting`, `listening`, `muted`, `paused`, `unavailable` |
| `SessionTasks.Lifecycle` | `active(PendingMessage?)`, `queued(PendingMessage?)`, `done(Stopped)` |
| `SessionTasks.StopReason` | `success`, `paused`, `appQuit`, `unexpectedExit` |
| `SessionTasks.PillStatus` | `completed`, `active`, `queued`, `paused` |
| `ReconnectReason` | `usageCheckpoint`, `engineFailure`, `displayChange`, `settingsChange` |
| `ConnectionStart` | `launcher`, `replay`, `resumeDisplay`, `nativeMic` |
| `DesktopSession.WebRTCStatus` | `normal`, `slow`, `reconnecting` |
| `SkydiveAppEvent.CloseReason` | `clientClosed`, `expired`, `protocolError`, `serverClosed` |

Stop sources (OBSERVED strings): `Escape pressed twice`, `Stop shortcut pressed`, `Stopped by hangup`, `Stopped from the menu`, `Stopped from the Dock`, `Stopped from composer`. The default stop chord is shown as `Command Shift Period to stop`.

### From shortcut to first action

Phase labels that appear in the UI and logs are OBSERVED: `preparing the connection`, `preparing the launcher video`, `waiting for launcher instructions`, `starting screen capture and connecting to Transceiver`, `connecting to Transceiver over WebRTC`, `Connected to Transceiver over WebRTC`, `starting the video` / `continuing the video`, `returning focus to the task`. The ordering below is INFERRED from those labels and from type fields.

```text
shortcut (helper XPC or in-app Carbon hotkey)
  └─ composer opens ─────────────► LaunchRequest._prepareVideo  ── capture + encoder warm-up
                                   PrimaryDotCache lookup (engine "dot", cached, prefetched)
                                   WebRTCReservation: reuse a saved offer/answer if not expired
  user types or speaks  (unconfirmedText / PendingAudioPrompt fragments)
  submit ─► HTTP POST offer + bootstrap JSON ─► answer (session.id, sdp)   [skipped if reserved]
         ─► data channel open ─► session.created (stateRevision, history)
         ─► warm-up picture already sent → live pictures at model cadence
  computer.commands (streamed) ─► gates ─► CGEvent / IOHID ─► computer.command.results
  stop | hangup | Esc Esc | task finish ─► held input released, peer torn down (WebRTCTeardown)
```

Bootstrap fields that travel with the offer (OBSERVED, `SkydiveAppBootstrap`): `model`, `messages`, `context`, `reasoningEffort`, `elapsedCredit`, `symbolicHotKeys`, `previews`, `canvases`, `ink`, `stateSnapshot`, `submissionID`, `history`, `stateCheckpoint`, `frameTelemetry`, `inspect`, `reserving`. Capability keys sent by the client include `command_extensions` and `client_action_freshness`. The answer is `{session:{id}, transport:{type, sdp}}`.

Limits (OBSERVED): offer ≤ 10 MiB, bootstrap session ≤ 8 MiB, task snapshot ≤ 7 MiB, application context (custom instructions) ≤ 32,768 bytes, one input 1–8,192 UTF-8 bytes, one event ≤ 65,536 bytes, history attachments ≤ 32 MiB per update.

**INFERRED.** Because the whole conversation state rides in the offer, the server can be ready to run the first frame at `session.created` without any extra round trips.

### Crash, quit and resume

Tasks persist in SQLite and come back paused, with a model-facing reason: `This task was automatically paused because the app crashed. Resume this task on user request.` and the matching `…because the user quit the app…` (OBSERVED). After a reconnect or display change the stream restarts with a warm-up picture. The model is told that earlier actions may already have happened and must not be repeated blindly (OBSERVED: `resetModelStream(warmupPicture:newConversation:)`, `Continue the unfinished tasks silently using the new picture. The display changed…`). Only one writer process may own an account's store (`Another Skydive session is using this account`, `writer_pid`, `writer_epoch`).

## 2. Media pipeline

### Screen capture

| Finding | Level | Evidence |
| --- | --- | --- |
| ScreenCaptureKit capture with an explicit frame interval, queue depth, pixel format, cursor flag and window exclusion | OBSERVED | Selectors `setMinimumFrameInterval:`, `setQueueDepth:`, `setPixelFormat:`, `setShowsCursor:`, `initWithDisplay:excludingWindows:`, `initWithDisplay:excludingApplications:exceptingWindows:` |
| The microphone is captured **through ScreenCaptureKit**, not AVAudioEngine | OBSERVED | `setCaptureMicrophone:`, `setMicrophoneCaptureDeviceID:`, `DesktopVideo.makeMicrophoneStream: SCStream`, `observeDefaultMicrophone` |
| System audio can be captured and mixed. The client's own audio is excluded | OBSERVED | `setCapturesAudio:`, `setExcludesCurrentProcessAudio:`, `skydive.sendSystemAudio`, `DesktopCapture.ScreenAudioMixer` |
| Skydive's own windows are hidden from the model unless "Let the model see Skydive's UI" is on | OBSERVED | `ScreenCaptureKit could not identify Skydive to hide its windows.`, `skydive.includeSkydiveUI` |
| The capture rate setting `skydive.fps` defaults to **60** and is clamped to 0.2–1000. A Bool `displayFrameRate` picks "Match Display (up to N)" instead of a fixed rate | OBSERVED (disassembly of the settings reader) | Literal 60.0 with clamp 0.2 / 1000.0 next to inline key `skydive.fps`; UI `Fixed Frame Rate`, `Match Display (up to ` |
| Frames reach the model at a separate **model cadence**, not at the capture rate | OBSERVED (type) / INFERRED (role) | `ModelVideoCadence {interval, earlyAllowance, nextTime}` |
| Instead of the system cursor, the client can draw its own arrow at the Mac pointer position into the video | OBSERVED | `Composite Cursor` · `Draw an arrow at the Mac pointer position in the video sent to the model.`, `ModelCursor {arrow, hotspot, screen, scale}` |
| The capture is padded right and bottom to encoder-friendly dimensions instead of being rescaled | OBSERVED | `PaddedScreenCapture {width, height, right, bottom}`, imports `kCVPixelBufferExtendedPixelsRightKey/BottomKey` |
| Scaling modes: integer division, power of two, or a target line count | OBSERVED | `DesktopScale {division, powerOfTwo, videoLines}`, `This resolution is too big for video. Choose a smaller scale.` |
| With several displays the model sees one composite: a large view that follows the mouse plus thumbnails with expiry. Clicking a thumbnail "peeks" at that display | OBSERVED | `MultiDisplayComposition {activeFrame, tiles, placeholder, outlinedBackgrounds}`, `ThumbnailBatch.Tile {capturedAt, expiresAt}`, model text quoted in [media path](skydive-media-path.md) |
| Each frame carries a display snapshot: view index and cursor position | OBSERVED | `DesktopCapture.DisplaySnapshot {view, cursor, x, y}` attached to `DesktopFrame` and `VideoPacket` |

Default model-video resolution and cadence: **UNKNOWN**. The only quality default found is the remote-playback setting `skydive.remoteQuality` (1.0, clamped 0.1–4).

### Video encoding

| Finding | Level | Evidence |
| --- | --- | --- |
| The app runs its own VideoToolbox H.264 encoder (**High profile, auto level**) with real-time, low-latency rate control, and feeds Annex B frames to libwebrtc through an external encoder factory | OBSERVED | Imports `kVTProfileLevel_H264_High_AutoLevel`, `kVTVideoEncoderSpecification_EnableLowLatencyRateControl`, `…EnableHardwareAcceleratedVideoEncoder`, `kVTCompressionPropertyKey_RealTime`, `…AllowFrameReordering`, `…MaxKeyFrameInterval(Duration)`, `…AverageBitRate`, `…ExpectedFrameRate`; types `ExternalScreenEncoderFactory`, `PreparedScreenEncoder` |
| Keyframes are forced on demand and tracked as requested versus sent | OBSERVED | `ExternalScreenEncoder.keyframes (requested, sent)`, `ExternalScreenFrame.forceKeyFrame`, `kVTEncodeFrameOptionKey_ForceKeyFrame` |
| An encoder is prepared before the session needs it, and a warm-up picture is encoded early | OBSERVED | `PreparedScreenEncoder`, `ExternalScreenEncoder.WarmupPicture`, `PictureMode.warmup*` |
| Frames carry an SEI payload and a display generation | OBSERVED (fields) / INFERRED (contents) | `FrameMetadata {sei, keyframeRequest}`, `ExternalScreenFrame {pixels, sei, forceKeyFrame, displayGeneration}`. Likely the display snapshot and timing, so the server can align each picture with its header |
| Encoder modes | OBSERVED | `ScreenVideoEncoder.Mode {lowLatency, realtime, software, archive}`; codecs `{h264, hevc, jpeg}`. HEVC and JPEG serve remote playback and recording |
| SDP parameters | OBSERVED | `profile-level-id`, `packetization-mode`, `level-asymmetry-allowed`; `Cannot negotiate Opus and H.264.` |
| A slow encoder is reported, not hidden | OBSERVED | `Local video encoding cannot keep up. Choose a lower FPS.` |

Bitrate, keyframe interval and whether frame reordering is off: **UNKNOWN**. Only the property names are imported. Low-latency rate control with frame reordering enabled would be unusual, so reordering is probably off (INFERRED).

### Audio

| Finding | Level | Evidence |
| --- | --- | --- |
| A custom WebRTC audio device receives app-mixed **48 kHz stereo PCM** | OBSERVED | `DirectAudioDevice` (`LKRTCAudioDevice`), `Skydive audio requires 48 kHz stereo PCM.` |
| Opus packet length and audio window are settings. The audio window defaults to 5 s (0.5–30) | OBSERVED | `ScreenAudioEncoding {opusPacketMilliseconds, sampleRate}`, `skydive.audioWindowSeconds` reader literals 5.0 / 0.5 / 30.0 |
| The audio device module can be created with voice processing bypassed | OBSERVED (selector) / UNKNOWN (value) | `initWithAudioDeviceModuleType:bypassVoiceProcessing:encoderFactory:…` |
| No speech output at all | OBSERVED (absence) | No `AVSpeechSynthesizer`, `NSSpeechSynthesizer` or TTS strings. `AVAudioPlayer` and `SystemSound` play only the `start.caf` / `end.caf` cues |
| The server must keep consuming audio and video, or the client reconnects | OBSERVED | `TC has not consumed 30 seconds of microphone audio. Reconnect to continue.`, `The model has fallen too far behind the video. Disconnect and reconnect.`, `Remote video exceeded the model queue.` |
| The client can flush server-side audio | OBSERVED | `{"type":"audio_clear"}` |
| Mic on and off are announced to the model as text | OBSERVED | `Audio input active.` / `Audio input inactive.` next to `voice.startPrompt` / `voice.stopPrompt` |
| Local speech detection only animates the voice orb | OBSERVED (parameters) / INFERRED (scope) | `BlossomTiming.Parameter {fftWindow, fftHop, speechFrames, meterAttack, meterRelease, speakingThreshold, idleThreshold, fadeIn, fadeOut, noiseFall, noiseRise, noiseRiseDuringSpeech, automaticGain}`. No client VAD gates the audio sent upstream |

**INFERRED.** Echo cancellation is unnecessary because Skydive never plays speech. Bypassing voice processing then keeps the native audio clean for the model. OpenDive speaks back, so it cannot copy this choice.

### Transport

| Finding | Level | Evidence |
| --- | --- | --- |
| Signaling is a single HTTP exchange to `https+skydive-v1://chatgpt.com/realtime/sd`. User agent `Skydive/1.0 (macOS) SkydiveEvents/1`; headers `X-Skydive-Preview`, `OpenAI-Cache-Expires-At` | OBSERVED | Strings; `CallSdpExchangeClient`; `Transceiver rejected the WebRTC offer (HTTP ` |
| **Reserved connection**: a complete offer/answer "ticket" (`sdp, key, cert, answer, sessionID, expiry, dotID, historyID, digest`) is saved encrypted in SQLite and reused. Its validity is probed with STUN. A failed reservation falls back to a fresh offer | OBSERVED | `ReservedOffer.Ticket`, `CREATE TABLE … rtc_reservation (singleton, id, pid, encrypted BLOB)`, `Skydive WebRTC reservation v1`, `Transceiver refused the WebRTC reservation (STUN `, `Used the reserved WebRTC answer.` |
| The data channel is pre-negotiated, with a fixed ID | OBSERVED (selectors) / INFERRED | `setIsNegotiated:`, `setChannelId:` on `LKRTCDataChannelConfiguration` |
| ICE candidates are gathered in full before the POST, and a candidate pool is pre-gathered | INFERRED | `Timed out gathering WebRTC candidates.`, `setIceCandidatePoolSize:` |
| The initial bandwidth estimate is set explicitly, and screenshare probing and padding are tuned | OBSERVED | `Cannot set the initial WebRTC bandwidth estimate.`, `setBweMinBitrateBps:currentBitrateBps:maxBitrateBps:`, field trials `WebRTC-ProbingScreenshareBwe/2.0,2875,80,40,-60,3`, `WebRTC-Pacer-PadInSilence`, `WebRTC-Bwe-ProbingBehavior/min_packet_size:0`, plus DTLS 1.3, SCTP SNAP and DTLS-in-ICE |
| A slow link is detected from WebRTC send delay and shown in the UI | OBSERVED | `SlowConnectionDetector {unhealthySamples, consecutiveHealthySamples, previousSendDelay}`, stats keys `totalPacketSendDelay`, `availableOutgoingBitrate`, `currentRoundTripTime` |
| The engine is resolved as a "dot", cached on disk and prefetched | OBSERVED | `PrimaryDotCache {entry{id, verifiedAt}, nextRefresh}`, `PrimaryDotCache.Prefetch`, `Library/Caches/PrimaryDots`, `https://chatgpt.com/backend-api/tbo/primary` |
| Other backends exist | OBSERVED | `SKYDIVE_SESSION_BACKEND_{DRIVER, TRANSCEIVER_APP, TRANSCEIVER_NATIVE}`; a WebSocket path with ping (`EngineConnection.socket`, `ping`, `webSocketMediaHistory`); developer engines with `tokenCommand` and `azureResource` |

### Data-channel events (`skydive_v1`)

OBSERVED wire names: `session.created`, `session.history`, `session.state_snapshot`, `computer.commands`, `computer.command.results`, `computer.input.nack`, `computer.inspect.started`, `computer.label.updated`, `computer.safety.started`, `computer.safety.finished`, `input.text.append`, `tool.result.submit`, `telemetry.report`, `memory.history.request/page`, `memory.attachment.request/chunk/unavailable`, `audio_clear`. The decoder enum `SkydiveAppEvent` has the cases `created`, `accepted(submissionID)`, `commands([Update])`, `label`, `safetyStarted`, `safetyFinished(checkID, outcome, explanation)`, `tool`, `inspectStarted`, `frameTelemetry`, `error(code, message, type)`, `closed(reason, frameTokenTotals)`, plus history, attachment and memory cases.

**A command update** (OBSERVED, `SkydiveAppEvent.Update`):

| Field | Meaning |
| --- | --- |
| `op` | `begin` · `delta` · `ready` · `cancelled` |
| `id` | Command ID, echoed in results and timing |
| `input_video_capture_ntp_ms` | Capture time of the frame the command was based on |
| `command` | `{body: String, kind, ink?, waitTimestamp?}` |
| `preview` | `{at: {x, y}, style}`, so a target can be shown before the command is final |
| `begins_typing`, `append` | Typing text arrives as deltas |
| `ink_preview`, `points` | Strokes stream point by point |

Safety outcomes: `allowed`, `blocked`, `cancelled`, `unavailable`. Client error codes include `execution_failed`, `revision_conflict`, `task_state_conflict`, `rate_limit_exceeded` and `too_many_canvases`.

## 3. Frame header, input queueing and the command language

### Per-frame header

OBSERVED template, in consecutive strings: `Date: {date}`, `Time: {time}`, `Monotonic time: {monotonic_s}`, `Frame time: {frame_time}`, `Round-trip time: {rtt_s}`, `Held modifiers: {modifiers}`, `Confirmed commands:` followed by `{recent_commands}`, then `NACK user-input scope=`. The struct feeding it is `PromptMetadata {statistics, heldModifiers, drawingContext, pacing, mousePosition(x, y), recentCommands(text, lastID), displayTime}` (OBSERVED).

**INFERRED.** The header also includes the drawing context (enabled tools, canvases), pacing state and mouse position, and it lists NACKs for user input that arrived since the last frame. Which side renders this template for the Transceiver backend is **UNKNOWN**. The client sends `client_monotonic`, and the template may serve only the DRIVER or WebSocket path.

### Input queueing

- Typed text goes up as `input.text.append`. It is acknowledged with an `accepted` event and stored with a server **input receipt** that records its token position (`context_items.start_pos`, `receipt BLOB`). Submission states are `sent` and `accepted` (OBSERVED).
- Inputs are tagged `user`, `commandResult` or `reviewResult` (`SkydiveAppSession.InputKind`) and held in `pendingInput` until the next picture: `Input queued for the next picture.`, `Sending command feedback with the next picture.` (OBSERVED).
- Command feedback is `result(text, media)`, `queueReminder` or `readOverflow` (`CommandFeedback.Message.Content`, OBSERVED).
- After a reset, submitted instructions are replayed with a new picture: `Replaying submitted instructions with a new picture` (OBSERVED).
- A spoken request gets a model-written summary of at most 512 bytes, used as a task alias: `spoken_summary`, `SpokenTaskAlias` (OBSERVED).

### Command verbs

The server-side command kinds are OBSERVED as `SkydiveAppEvent.Command.Kind`:

| Group | Verbs |
| --- | --- |
| Pointer | `move`, `click`, `drag`, `scroll`, `angle` |
| Keyboard | `press`, `hold`, `release`, `hotkey`, `text` |
| Timing | `sleep`, `wait` |
| Review | `confirm`, `cancelConfirmation` (`confirm.cancel`) |
| Shapes and labels | `box`, `fill`, `rect`, `line`, `platter`, `circle`, `arc`, `polyline`, `label`, `canvas`, `canvasList`, `clearAnnotations` |
| Freehand ink | `ink`, with tools `pen`, `pen2`…`pen7`, `bg`, `eraser`, `selection`, `text1` and gestures `stroke`, `hold`, `lift`, `move`, `down`, `on`, `off`, `copy`, `cut`, `paste` |
| Session and tasks | `inspect`, `stop`, `hangup`, `activate`, `dismiss`, `finish` |

Argument keys (OBSERVED, `Command.Keys`): `x`, `y`, `absolute`, `relative`, `button`, `dx`, `dy`, `key`, `character`, `name`, `text`, `ms`, `from`, `to`, `center`, `radius`, `points`, `at`, `origin`, `size`, `title`, `style`, `degrees`, `timestamp`, `action`, `drawing_id`, `canvas_id`, `start`/`end`, `task_id`.

### Grammar and semantics

Validation messages show the text grammar the model writes (OBSERVED):

| Command | Grammar and rules |
| --- | --- |
| Move | `move X,Y [SPEED]`, absolute picture coordinates inside the picture, or `+`/`-` for relative offsets. Presets `deliberate`, `balanced`, `fast`. Ordinary moves use logarithmic timing calibrated at 600 points. An explicit SPEED (≥ 1 point/s) makes the duration distance ÷ speed |
| Drag | Hold the button, send one timed `move` to the destination, then release. Skydive interpolates the path. Waypoints give curves |
| Scroll | `scrollDY` or `scrollDY,DX`, integer pixels |
| Sleep and wait | `sleep` / `sleepMILLISECONDS`. **`wait TIMESTAMP`** waits for an absolute, non-negative client monotonic time in seconds |
| Confirm | `confirm MILLISECONDS X,Y`, positive duration, absolute picture coordinates, local Mac only, `release` first |
| Release | `release` takes no arguments and clears all holds. It is required before `text`, `confirm` or a symbolic hotkey while anything is held |
| Hotkeys | Symbolic hotkeys must be enabled in settings. Keys missing from the layout must use `text` |
| Shapes | `line X1,Y1,X2,Y2`, `circle CX,CY,R`, `arc CX,CY,R,START,END`, `polyline …`, `platter X1,Y1,X2,Y2 [tint] [radius]`, `label X,Y [COLOR] [style STYLE \| size N] [font "NAME"] [emphasized] [id NAME] : TEXT` |
| Ink | `@1`…`@10000` speed on pens, `bg on [COLOR]` / `bg off`, `selection copy\|cut\|paste [X,Y]`, `text1 [COLOR] [SIZE] X,Y:TEXT` |
| Format | One command per line. `Invalid line break in a Skydive command.` |

Two syntaxes exist: `DesktopCommandSyntax {original, amended}`. The amended form is "Updated drawing instructions, glass annotations, and canvas windows" (OBSERVED).

**Coordinate space.** Coordinates are picture pixels of the frame the model saw. `Drawing sizes use picture pixels, the same units as click coordinates.` The client tells the model the scale: `Use picture coordinates. 100 picture pixels span …`. Cursor reports and display bounds use desktop points (OBSERVED).

**Streaming execution.** The client executes on `ready`. Text is typed as `delta`s arrive (`LiveTyping`, `Command before typing completed.`, `Overlapping typing command.`, `Invalid typing delta.`). Ink strokes are previewed as their points stream in (`InkPreview`, `Overlapping ink previews.`). All of this is OBSERVED. Local text parsing also exists (`streaming_parser`, `tokenCommand`, `DesktopInput.CommandFormat {literalText, reply, appAction}`), probably for the non-v1 backends (INFERRED).

**Error handling.** Invalid commands are reported back, not guessed (`Invalid Skydive command argument.`, `Unsupported Skydive command `). Stale commands are skipped: `Skipped Skydive command: stale input context.`, `Skipped command without a current display picture.` After an interruption: `The rest of the affected reply was skipped. All held keys, modifiers, and mouse buttons were released.` (all OBSERVED).

**Time compensation.** `ReplyProgress.sleepCredit` sits next to the string ` ms covered by request/reply).` (OBSERVED). A model `sleep` is likely shortened by time already spent in transit (INFERRED).

## 4. User control

| Mechanism | What it does | Level | Evidence |
| --- | --- | --- | --- |
| Synthetic event tagging | Skydive's own events carry source user data, so its monitor can tell them from physical input | OBSERVED (API) / INFERRED (use) | `CGEventSourceSetUserData`, `CGEventSourceSetLocalEventsSuppressionInterval`, `PhysicalInputMonitor`, `PointerPassthrough.startObserver(CGEventType…)` |
| Quiet periods | Separate "extra time" settings after pointer motion, keys and modifiers, and clicks, drags or scrolls | OBSERVED | `Pointer Quiet Period`, `Keyboard Quiet Period`, `Click Quiet Period` and their descriptions; `PhysicalInputMonitor.State.quietPeriods [Activity: …]` |
| Interruption boundary | Each physical activity (`pointer`, `keyboard`, `click`) opens a boundary `{revision, latest, resumeAfter, began}`. Commands inside it are refused, held input is released, and `pictureRequiredAfter` forces a fresh frame | OBSERVED | `UserInputInterruption.State`, `DesktopInput.InputGuard {accepts, releaseForConflict, requireFreshPicture, isUninterrupted}`, `Blocked or interrupted by user input.` |
| NACK to the server | User input is reported with a scope, so the model knows its control was contested | OBSERVED | `computer.input.nack`, `NACK user-input scope=`, `Observation {nack, advertisedNackTimes}` |
| Composer steering | Opening the composer mid-task pauses agent input. Submitting interrupts the current commands | OBSERVED (names) / INFERRED (order) | `releaseInputForComposerPause()`, `Commands interrupted for launcher steering.`, `SessionSteering.CommandState {composing, menuOpen, lastPause}` |
| Esc | A Carbon hotkey for Escape while working. Two presses stop. A single Escape that is not consumed is forwarded to the focused app | OBSERVED (names) / INFERRED (single-press rule) | `escapeHotKey`, `lastEscape`, `Escape pressed twice`, `Could not forward Escape to the focused app.`, `Reconnecting in …). Escape cancels.` |
| Click countdown | `confirm MS X,Y` shows a pending click with a timer at the target. Phases `reviewing → elapsed` (click runs) or `continued` (user pressed Tab). While a review is pending, the model is told to wait, act, or send `confirm cancel`. Physical input presumably interrupts it like any other action | OBSERVED (phases, strings) / INFERRED (user interruption) | `ClickPacing.Review {point, command, deadline, phase}`, `ClickPausePill`, `user pressed Tab to continue`, `review interval elapsed`, `review_cancelled`, `Send approval for this action immediately`, `A review is pending. Click or press a key when ready, or use confirm cancel to dismiss it.` |
| Safety review | A server check gates an action. The UI shows its progress and any block | OBSERVED | `computer.safety.started/finished`, `GuardianWait {check_id, client_wait_ms}`, `Checking this action for safety`, `Action blocked by auto-review`, `Task stopped for safety`, `ComposerModel.GuardianCheck {inactive, checking, dismissed}` |
| Shared cursor | Cursor styles `system`, `black`, `cua`, `clickEffects`, `skydive`. **System Cursor (Takeover)** moves the real pointer. The other styles park the user's pointer and draw separate agent and user cursor panels | OBSERVED | `CursorTreatment`, `SharedControlCursors {agent, user, blossom}`, `System Cursor lets Skydive take over the Mac pointer. The other styles keep your pointer parked while Skydive works.`, `CGDisplayHideCursor`, `CGWarpMouseCursorPosition` |
| Pointer delivery check | Before continuing, the client waits until its posted pointer events have been delivered | OBSERVED | `Timed out waiting for pointer delivery.`, `PointerPassthrough.Delivery`, `Timed out making Skydive's windows click-through.` |
| Event methods | `cgEvent`, `cgEventPointerLock`, `ioHIDPostEvent`, `ioHIDManager` | OBSERVED | `RelativeMouseMethod`, `IOHIDPostEvent`, `IOHIDSystem is unavailable.` |
| Focus protection | Prevents other apps from stealing focus during work, and hides Skydive's own focus borrowing from the target app | OBSERVED | `SystemFocusStealPreventer`, `SyntheticAppFocusEnforcer`, `BorrowedFocusNotifications {lossSuppressed, returnDeadline}`, `Keyboard focus changed during model input.` |
| Secure Input | Detects which process holds Secure Event Input and handles keyboard focus around it | OBSERVED | `IsSecureEventInputEnabled`, `SecureInputFocus.Snapshot {secure, secureInputPID, focused, frontmostPID}`, `Could not acquire keyboard focus for Secure Input: ` |
| Typing hygiene | Turns off macOS double-space-to-period while typing and restores it afterwards. 0.25 ms between key events by default | OBSERVED | `PeriodSubstitutionGuard`, `NSAutomaticPeriodSubstitutionEnabled`, `SkydivePeriodSubstitutionRestore`; `The default is 0.25 ms, matching Sky.` |
| Type to Skydive while it works | Keystrokes can stay in the composer while the agent operates other apps (`automatic`, `on`, `off`). An experimental mode uses a separate virtual mouse | OBSERVED | `VirtualKeyboardMode`, `Type to Skydive while it controls your apps`, `Virtual Mouse Input (Experimental)` |
| Private-browsing awareness | A localized list of window-title markers for private browsing | OBSERVED (strings) / UNKNOWN (policy) | `Private Browsing`, `Navigation privée`, `Navigazione anonima`, … |

Production quiet-period values are **UNKNOWN**. The developer setting describes them as "extra time", which suggests a built-in base delay plus an optional addition (INFERRED).

## 5. UI and interaction design

| Surface | Design | Level | Evidence |
| --- | --- | --- | --- |
| Composer | A floating Liquid Glass panel 12 pt below the menu bar (offset 0–120). Forms `collapsed`, `expanded`, `orb`. Presentation `resting` or `editor`. The resting state shows a placeholder, a stop hint or a saved draft | OBSERVED | `GlassComposer`, `GlassForm`, `ComposerState`, `Composer Top Offset … Defaults to 12 points.`, `skydive.composerTopOffset` reader (12, max 120) |
| Activity platter | Rows below the composer: task title with shimmer, voice, notices, usage, Blossom | OBSERVED | `ActivityPlatterModel.Activity {task(title, shimmers, session, id), voice, notice, usage, blossom}` |
| Working pill | `blossom`, `delaying`, `visible`, `returningToStandby`, `hidden`; a "receding" title reveal | OBSERVED | `ComposerWorkingPill`, `nextTitleReveal` |
| Blossom | A Metal voice orb whose lighting and petals follow the microphone level and an integrated speech phase. Timing presets `standard`, `fasterRelease`, `fasterReleaseAndFade`, `custom` | OBSERVED | `Shaders/BlossomSurface.metal` (`BlossomUniforms`: voice level, speech phase, rim light, `breathScale`, `flight`), `BlossomTiming.Preset` |
| Agent cursor | A Blossom-styled cursor (`voice`, `text`, `stopped`, `legacy`) with spring motion, edge timing, click ripples and an optional angle | OBSERVED | `BlossomCursor.Mode`, `SkydiveCursorMotion {Segment, Spring, EdgeTiming}`, `SkydiveCursorFrame.Ripple`, `angle` command |
| Annotations | Glass platters, labels (SF text styles; `[[sf:name]]` for SF Symbols), shapes, raster ink with pens and a marker background, canvases as separate glass windows (≤ 32). A plain click dismisses an annotation | OBSERVED | `DesktopDrawingOverlay`, `PlatterGlassView`, `RasterInkPen/Marker`, `DesktopCanvasWindows`, `Canvas list exceeds 32 entries.`, `Use a plain left click to dismiss an annotation.` |
| Annotations versus clicks | Changing an annotation invalidates clicks until there is a fresh picture | OBSERVED | `Annotation changed. Check a fresh picture before clicking.` |
| Flight and receipt | A procedural parachute wing (`struct Flight {time, wind, lift, inflation}`) for onboarding and composer flight. A paper-sheet shader (`SubmittedInk.metallib`, `ReceiptRenderer`) for submit and success receipts. Dock motion blur | OBSERVED | Embedded Metal source; `ComposerFlight`, `ParachuteCanopy`, `ReceiptPaper`, `Lifecycle.Stopped.successReceipt`, `DockMotionBlur.metal` |
| Speed and effort | Model speed options come from the server (`id, label, caption, model`). Reasoning effort runs `none`, `xlow`, `low`, `medium`, `high`, `xhigh`, `2xhigh`, `3xhigh`, `max`; composer gauge icons `instant`, `low`, `medium`, `high`, `extra-high`, `max`, `pro` | OBSERVED | `ModelSpeedOptions.Option`, `SkydiveProtocol.ReasoningEffort`, `Assets.car` names `composer-gauge-*` |
| Cursor speed | `deliberate`, `balanced`, `fast` | OBSERVED | `CursorSpeed` |
| Usage | Primary and secondary windows `{usedPercent, limitWindowSeconds, resetAt}`, credit warnings per model, recovery actions `addCredits`, `addWorkspaceCredits`, `getMoreUsage`, `requestMore`, `viewUsage`. Long sessions reconnect at usage checkpoints | OBSERVED | `SkydiveUsageLimit`, `https://chatgpt.com/backend-api/wham/usage`, `Out of usage until `, `ReconnectReason.usageCheckpoint` |
| Onboarding | `welcome → permissions → shortcut → account → microphone`, then seven practice exercises in fake apps: `videoSearch`, `flyerAnnotate`, `expenseForm`, `scheduleMeeting`, `podcastTrim`, `readablePoster`, `removeDuplicates`, then `finish → openingLauncher → complete` | OBSERVED | `SkydiveOnboarding.Step`; resources `PracticeVideo.mp4`, `SummerFestival@2x.png`, `OnboardingKeyboard@2x.png`; `Skydive is better with voice`, `Continue without voice` |
| Permission guide | A floating accessory window beside System Settings with a draggable app icon and arrow hints. Only Screen Recording and Accessibility are required. The microphone is optional | OBSERVED | `SkyPermissions.SystemSettingsAccessoryWindow`, `DraggableApplicationView`, `PermissionGuideArrowWindow`; `SkydivePermissions.Permission {accessibility, screenRecording}` |
| Memory and notes | Per-task notes in a small virtual file system edited with an `*** Begin Patch` format, permanent memory, a `preferences.md` seed, and a notes window | OBSERVED | `VFSCommand`, `VFSPatch`, `Enclose the patch in *** Begin Patch and *** End Patch.`, `<task_notes task_id=`, `preferences.md` |

## 6. Latency and performance techniques

| Technique | Level | Evidence and reasoning |
| --- | --- | --- |
| Offer/answer reserved ahead of time, stored encrypted on disk, validated with STUN, with fallback | OBSERVED | §2 Transport |
| Encoder prepared and warm-up picture sent before the first live frame | OBSERVED | `PreparedScreenEncoder`, `PictureMode.warmup*` |
| Video and connection prepared while the user is still typing or speaking | OBSERVED (names) / INFERRED (overlap) | `LaunchRequest._prepareVideo`, `preparing the launcher video`, `SessionStartup.Attempt {speechStart, offer, dotAttached, cacheTime}` |
| Engine "dot" lookup cached and prefetched | OBSERVED | `PrimaryDotCache.Prefetch`, `engine_selection_ms`, `dot_lookup_ms` |
| Conversation state carried in the offer, so the first frame needs no extra round trips | OBSERVED (fields) / INFERRED | `SkydiveAppBootstrap.stateSnapshot/history` |
| Commands streamed in phases. Typing and ink begin before a command is final | OBSERVED | `Update.op`, `beginsTyping`, `append`, `inkPreview` |
| Absolute `wait` on the client clock, plus sleep credit for round-trip time | OBSERVED | `wait TIMESTAMP`, `sleepCredit` |
| Model cadence separated from the capture rate | OBSERVED | `ModelVideoCadence` |
| **`DisplayFrameFence`**: after a display switch, frames from the old generation are held or discarded and commands wait for a fresh picture | OBSERVED (fields) / INFERRED | `{generation, switching, firstTime, latestTime, oldTime, firstIteration, latestIteration}`, `holdingDisplaySwitchFrames`, `The pointer changed displays. Wait for a fresh picture.` |
| **`SkydiveFrameSubmissionFence`**: a generation counter that stops stale frames from being submitted after a reset | OBSERVED (field) / INFERRED | `{generation}` on `SkydiveAppSession` |
| Padding instead of scaling, a hardware encoder and an initial bandwidth estimate | OBSERVED | §2 |
| Per-stage timing: submit→accepted→ready, capture→ready, ready→start, execution, video queue→send, send→first token, input preparation, wait→inject, TTFT, TBT | OBSERVED | `AVASTiming.Stage`; telemetry `capture_to_ready_ms`, `ready_to_start_ms`, `execution_ms` |
| Back-pressure watchdogs reconnect instead of drifting further behind | OBSERVED | 30 s audio consumption, video-queue overflow |
| "Header compression" | **Correction** | `HeaderCompression` is a SwiftUI and CALayer animation of the composer's submit header (`SubmitHeader {motion, showInk, fold, width, reduceMotion}`). It is not compression of the frame header on the wire |

## 7. Telemetry and local storage

At field-name level only.

| Store or stream | Fields | Level |
| --- | --- | --- |
| Account database (WAL, `synchronous=FULL`) | `context_inputs`, `context_input_media`, `context_windows`, `context_items (start_pos, receipt, audio_input_sequence)`, `history_sessions`, `history_entries (role, text, position, has_video, has_audio, is_command_feedback)`, `history_tasks`, `history_typed_requests`, `history_reply_state`, `history_assistant_chunks`, `history_message_chunks`, `task_meta`, `tasks (title, state, reason, hidden, …)`, `note_files`, `video_archive_progress` | OBSERVED |
| Primary task store (v4) | `state (revision, writer_epoch, …)`, `pending`, `tasks`, `files (ciphertext)`, `file_task_refs`, `history_items (kind: observation, image_header, system_prompt, …)`, `file_item_refs`, `history_blobs (sealed)`, `history_session`, `rtc_reservation (encrypted)` | OBSERVED |
| Local input statistics | `activity.sqlite3` in `Library/Application Support/LocalInputStatistics`: `activity(local_hour, metric, total)` with metrics `millimeters`, `clicks`, `drags`, `scrolls`, `keyPresses`, `characters`, `words`, `activeSeconds` | OBSERVED. Whether it is uploaded is UNKNOWN |
| Transceiver telemetry | `telemetry.report {records[{type: startup \| firstAcceptedToken \| command \| guardian, observed_at_ntp_ms, data}]}`, batched with a quiet period and a maximum delay | OBSERVED |
| Frame telemetry from the engine | `frameID`, `inputVideoCaptureNTPMilliseconds`, `metrics.service` / `metrics.engine` maps, `frameTokenTotals` | OBSERVED |
| Product analytics (protobuf, Statsig) | `SkydiveSessionLifecycle`, `SkydiveSessionUsage`, `SkydiveProductUsage (engagedMs, launcherFocusedMs, bidiListeningMs, nativeMicrophoneEnabledMs, manualPromptCount, …)`, `SkydiveOnboardingMilestoneObserved`, `SkydiveEngineConnectionRetried`; milestones `FIRST_FRAME`, `FIRST_ACTION`, `READY`, `USAGE_*`; issues `DOT_LOOKUP_*`, `TRANSCEIVER_*`, `SCREEN_RECORDING`, `ACCESSIBILITY`, `MICROPHONE` | OBSERVED |
| Logs and recordings | Session log window (raw messages, reasoning, commands, notes), `Library/Logs/Skydive/Drawing` (64 MB screenshot cap), optional recordings to `~/Documents/Skydive` with embedded "movie instructions" | OBSERVED |
| Feedback | `…/backend-api/conversation/voice/skydive/feedback/complete`; `No video or audio is attached to the feedback.` | OBSERVED |

## Corrections to earlier notes

- [skydive-media-path.md](skydive-media-path.md) describes the model as writing a text command language that the Mac parses while it streams. On the v1 Transceiver path the client receives **structured, phased command updates**. The text grammar is real (validation strings, `body` field), but parsing it is mostly a server concern there.
- The same note gives the action format as "text, picture coords". Each command also carries `input_video_capture_ntp_ms`, which ties the action to the frame that informed it.
- `HeaderCompression` is a UI animation, not a wire optimization.
- Microphone capture uses ScreenCaptureKit (`setCaptureMicrophone:`), not a separate audio engine.

## What OpenDive should copy

Each item maps to a section of [session-engine.md](../design/session-engine.md), in priority order.

1. **Tie every command to its frame and check freshness at execution time.** (*Step protocol → Freshness*) Put a frame ID and capture time on each step. Have each command line inherit them. Refuse a command if the display generation changed, a user-input boundary opened, or an annotation changed after that frame. Report the refusal as `stale` in the next step. This is Skydive's `input_video_capture_ntp_ms`, `DisplayFrameFence` and `stale input context` path.
2. **Treat takeover as a boundary with re-observation.** (*User control → Takeover*) Keep three quiet-period clocks (pointer, keyboard, click). On physical input: stop the reply, release every held key and button, record a NACK with its scope for the next header, and require a frame captured *after* the input before acting again. Tag synthetic events with `CGEventSourceSetUserData` so the monitor can tell them apart.
3. **Add absolute timing to the header and command set.** (*Step protocol*) Add `Monotonic time` and `Frame time` to the header, a `wait T` command keyed to that clock, and sleep credit for round-trip time. On a hosted model with seconds per step, this is the only way to make timed actions (video scrubbing, games) land correctly.
4. **Execute while streaming, in phases.** (*Step protocol → parsing*) Keep the line parser, and expose internal `begin`/`delta`/`ready` events. Start moving the visible agent cursor toward a target as soon as its coordinates parse, and type `text "…"` incrementally. Only a click or key press waits for `ready`. Typing should follow the active field and pause if focus changes (`Keyboard focus changed during model input`).
5. **Replace the spoken yes/no with a click countdown for outward actions.** (*Being a person → confirmations*) Implement `confirm MS X Y`: show a countdown at the target, let Tab send immediately, let Esc or physical input cancel under the takeover rules, and let the model withdraw it with `confirm cancel`. Skydive keeps the voice question for high-risk taxonomy items and uses the countdown for the common case. The Codex [confirmations policy](#appendix-related-policy-in-chatgptapp) is a usable taxonomy.
6. **Warm everything before the user finishes.** (*The conversation loop → Staging*) When the panel opens: start capture, prepare the encoder and send a warm-up frame, open the gateway WebSocket, and stage a `generate:false` frame. This matches Skydive's composer-open preparation and complements our staging during speech.
7. **Hide our own UI from the model by default** with SCK window exclusion, and draw our own pointer arrow into frames (`Composite Cursor`). Make both settings. (*Outputs → Marks*)
8. **Handle multiple displays with a composite.** Use a large view that follows the mouse, plus aging thumbnails the model can "peek" at. Fence frames across display switches. (*Step protocol → frame*)
9. **Typing hygiene.** Disable double-space-to-period while typing and restore it afterwards. Detect Secure Input holders and refuse to type into them. Use about 0.25 ms between key events. (*Hands*)
10. **Instrument the same stages** (`submit→accepted→ready`, `capture→ready`, `ready→start`, `execution`, TTFT) in our session JSONL. That makes our numbers comparable with Skydive's. (*Measurement*)
11. **Persist tasks so a crash or quit leaves them paused, not lost**, with a model-facing reason on resume. Never repeat earlier actions blindly after a reset. (*New: recovery*)

**What not to copy.** Skydive bypasses echo cancellation because it never speaks. OpenDive talks back, so keep voice processing on. Its server-side command parsing, reserved WebRTC sessions and frame injection depend on OpenAI infrastructure. With the Magpie gateway, the equivalent is a long-lived WebSocket, chained responses and staged frames.

## Open questions

1. Default production values for model-video resolution and cadence, bitrate, keyframe interval, Opus packet length and base quiet periods. These live in code paths or remote config we did not trace, or come from Statsig.
2. Which side renders the frame header template on the Transceiver path, and whether the SEI payload carries the display snapshot or timing.
3. The exact single-Escape behavior: interrupt the current reply, or only forward the key.
4. Whether `confirm` is required by the server for certain actions (guardian policy) or left to the model.
5. What `inspect` returns: a full-resolution still, an accessibility snapshot (an `AccessibilitySupport` tree renderer is linked), or both.
6. Whether `LocalInputStatistics` stays on the Mac.
7. What the DRIVER and WebSocket backends are used for in production.

## Appendix: related policy in ChatGPT.app

`cua_node/lib/node_modules/@oai/cua/docs/tinysky-alt-confirmations.md` (OBSERVED) is the confirmation policy for the older Codex Computer Use path. It sorts actions into four modes: **hand-off required** (for example, the final step of a password change), **always confirm at action time** (deleting data, sending messages to third parties, financial transactions, installing software, changing security settings), **pre-approval works** (logging in, uploading files, sending sensitive data with a named destination), and **no confirmation** (cookie banners, downloads). Its hygiene rules: confirm only immediately before the impactful step, explain the risk and the mechanism, and never treat third-party content as permission. Whether Skydive's guardian uses the same taxonomy is **UNKNOWN**, but it is a sound default for OpenDive.
