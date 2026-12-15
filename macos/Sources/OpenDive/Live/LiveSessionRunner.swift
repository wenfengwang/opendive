import AppKit
import ApplicationServices
import AVFoundation
import CoreGraphics
import OpenDiveCore
import OpenDiveLive
import os

private enum LiveSessionPreparationError: LocalizedError {
    case screenRecording
    case accessibility
    case deviceControl

    var errorDescription: String? {
        switch self {
        case .screenRecording:
            PrivacyPermissions.usesUnifiedDeviceControl
                ? "Allow Screen Recording for OpenDive in System Settings › Privacy & Security › Screen & System Audio Recording, then quit and reopen OpenDive."
                : "Allow Screen Recording in System Settings, then quit and relaunch OpenDive."
        case .accessibility:
            "Allow Accessibility in System Settings, then start a session."
        case .deviceControl:
            "Allow OpenDive in System Settings › Privacy & Security › Device Control and Data Access, then try again."
        }
    }
}

@MainActor
final class LiveSessionRunner {
    private static let log = Logger(subsystem: "ai.opendive.mac", category: "live")
    private static let voiceContext = """
        You are OpenDive, a live voice assistant on this Mac. The user is speaking to you through the microphone, and the video shows the display under their pointer. Reply to speech with one concise, natural sentence and put your spoken reply in one computer.label command; OpenDive reads label text aloud. You can also control the Mac with the computer commands (move, click, drag, scroll, text, press, hold, release, sleep). When the user asks you to act, act directly. Before a destructive or consequential action (send, delete, purchase, submit), explain and ask the user in a label, wait for their spoken agreement, then act. Do not send status or filler labels. Do not use drawing commands.
        """

    var onFailure: ((String) -> Void)?

    private let panel: PanelController
    private let auth: ChatGPTAuth
    private let io: VoiceIO
    private let monitor = TakeoverMonitor()
    private let marks = MarkOverlay()
    private lazy var keyboardHands = MacHands(takeover: monitor, marks: marks, observedFocus: { MacHands.observeKeyboardFocus() })
    private var liveHands: LiveHands?
    private var actionTask: Task<Void, Never>?
    private var actionContinuation: AsyncStream<(commandID: String?, action: LiveComputerCommand)>.Continuation?
    private var actionTracker = LiveActionTracker()
    private var thinkingReset: Task<Void, Never>?
    private var audioTap: LiveAudioTap?
    private var session: LiveWebRTCSession?
    private var capture: LiveScreenCapture?
    private var events: Task<Void, Never>?
    private var speech = LiveSpeechExtractor()
    private var speechQueue = LiveSpeechQueue()
    private var active = false
    private var reportedFailure = false
    private var sessionReady = false
    private var labelShownAt: TimeInterval?
    private let confirmationMode: LiveConfirmationMode = .autoApprove

    init(panel: PanelController, auth: ChatGPTAuth) {
        self.panel = panel
        self.auth = auth
        let credentials = OpenAIVoiceCredentials(auth: auth)
        self.io = VoiceIO(voiceFactory: { host, playback in
            OpenAIVoice(host: host, playback: playback, credentials: credentials)
        })
    }

    func prepare() async throws {
        do {
            Self.log.info("Preparing live session: checking ChatGPT account")
            _ = try await auth.accessToken()
            try Task.checkCancellation()
            Self.log.info("Preparing live session: microphone (status \(AVCaptureDevice.authorizationStatus(for: .audio).rawValue))")
            guard await Microphone.requestPermission() else { throw VoiceIOError.microphoneDenied }
            try Task.checkCancellation()
            if PrivacyPermissions.usesUnifiedDeviceControl {
                let controlAllowed = AXIsProcessTrustedWithOptions(["AXTrustedCheckOptionPrompt": true] as CFDictionary)
                Self.log.info("Preparing live session: device control allowed=\(controlAllowed, privacy: .public)")
                guard controlAllowed else { throw LiveSessionPreparationError.deviceControl }
                try Task.checkCancellation()
                let screenAllowed = CGPreflightScreenCaptureAccess() || CGRequestScreenCaptureAccess()
                Self.log.info("Preparing live session: screen recording allowed=\(screenAllowed, privacy: .public)")
                guard screenAllowed else { throw LiveSessionPreparationError.screenRecording }
            } else {
                let screenAllowed = CGPreflightScreenCaptureAccess() || CGRequestScreenCaptureAccess()
                Self.log.info("Preparing live session: screen recording allowed=\(screenAllowed, privacy: .public)")
                guard screenAllowed else { throw LiveSessionPreparationError.screenRecording }
                try Task.checkCancellation()
                let accessibilityAllowed = AXIsProcessTrustedWithOptions(["AXTrustedCheckOptionPrompt": true] as CFDictionary)
                Self.log.info("Preparing live session: accessibility allowed=\(accessibilityAllowed, privacy: .public)")
                guard accessibilityAllowed else { throw LiveSessionPreparationError.accessibility }
            }
        } catch {
            Self.log.error("Live session preparation failed: \(error.localizedDescription, privacy: .public)")
            throw error
        }
    }

    func start() async throws {
        guard !active else { return }
        Self.log.info("Starting live session")
        active = true
        panel.updateStatus("Connecting…")
        reportedFailure = false
        sessionReady = false
        speechQueue.reset()
        speech.reset()

        let target = await LiveScreenCapture.targetSize(maxLongEdge: 1280) ?? (width: 1280, height: 720)
        let configuration = LiveWebRTCConfiguration(
            context: Self.voiceContext,
            videoWidth: target.width,
            videoHeight: target.height,
            videoFPS: LiveScreenCapture.defaultFPS,
            minBitrateBps: 250_000,
            currentBitrateBps: 1_000_000,
            maxBitrateBps: 2_500_000
        )
        let session = LiveWebRTCSession(
            configuration: configuration,
            tokenProvider: { [auth] forceRefresh in try await auth.accessToken(forceRefresh: forceRefresh) },
            eventHandler: { [weak self] event in
                Task { @MainActor in self?.handle(event) }
            }
        )
        self.session = session
        let tap = LiveAudioTap(session: session)
        self.audioTap = tap
        io.setLiveTap(tap)

        let capture = LiveScreenCapture(
            targetWidth: target.width,
            targetHeight: target.height,
            fps: LiveScreenCapture.defaultFPS
        )
        capture.onError = { [weak self] message in
            Task { @MainActor in self?.fail(message) }
        }
        self.capture = capture

        do {
            try await capture.start { [weak session] pixelBuffer, timestamp in
                session?.pushVideoFrame(pixelBuffer, timestampNs: timestamp)
            }
            try Task.checkCancellation()

            let (stream, sink) = AsyncStream.makeStream(of: (ListenerEvent, TimeInterval).self)
            events = Task { [weak self] in
                for await (event, receivedAt) in stream {
                    guard let self, self.active, !Task.isCancelled else { break }
                    self.listen(event, receivedAt: receivedAt)
                }
            }
            try await io.start(transcribe: false) { event in
                sink.yield((event, ProcessInfo.processInfo.systemUptime))
            }
            io.voice.onStartedSpeaking = { [weak self] heardAt in
                Task { @MainActor in self?.voiceStartedSpeaking(heardAt: heardAt) }
            }
            io.voice.onFinishedSpeaking = { [weak self] in
                Task { @MainActor in self?.voiceFinishedSpeaking() }
            }
            try Task.checkCancellation()
            monitor.onTakeover = { [weak self] _, _ in
                Task { @MainActor in self?.handleTakeover() }
            }
            monitor.onRelease = { [weak self] in
                Task { @MainActor in self?.handleRelease() }
            }
            _ = monitor.start()
            liveHands = LiveHands(takeover: monitor, keyboard: keyboardHands, geometry: { [weak capture] in capture?.geometry })
            startActionPipeline()
            _ = try await session.start()
            Self.log.info("Live session connected")
            panel.updateStatus("Listening")
            try Task.checkCancellation()
        } catch {
            Self.log.error("Live session start failed: \(error.localizedDescription, privacy: .public)")
            active = false
            events?.cancel()
            events = nil
            teardownActions()
            io.voice.onStartedSpeaking = nil
            io.voice.onFinishedSpeaking = nil
            panel.updateStatus(nil)
            session.stop()
            self.session = nil
            io.setLiveTap(nil)
            self.audioTap = nil
            io.voice.stopSpeaking()
            capture.onError = nil
            capture.stop()
            self.capture = nil
            throw error
        }
    }

    func stop() {
        Self.log.info("Stopping live session")
        active = false
        events?.cancel()
        events = nil
        teardownActions()
        cancelThinkingReset()
        speechQueue.reset()
        speech.reset()
        io.setLiveTap(nil)
        audioTap = nil
        io.voice.onStartedSpeaking = nil
        io.voice.onFinishedSpeaking = nil
        io.voice.stopSpeaking()
        panel.updateStatus(nil)
        if let session {
            let diagnostics = session.diagnostics()
            Self.log.info("Live session summary: videoFrames=\(diagnostics.videoFramesPushed) messages=\(diagnostics.messagesReceived) audioQueued=\(diagnostics.audioQueuedFrames) audioDelivered=\(diagnostics.audioDeliveredFrames) audioDropped=\(diagnostics.audioDroppedFrames)")
        }
        session?.stop()
        session = nil
        capture?.onError = nil
        capture?.stop()
        capture = nil
        panel.updateLevel(0)
    }

    func finish() async {
        capture?.stop()
        capture = nil
        session?.stop()
        session = nil
        await io.stop()
    }

    private func handle(_ event: LiveSessionEvent) {
        guard active else { return }
        switch event {
        case .dataChannelOpened:
            break
        case .message(let data):
            guard let decoded = try? LiveServerEvent.decode(data) else {
                Self.log.error("Could not decode a live session event: \(Self.rawText(data), privacy: .public)")
                return
            }
            if decoded.needsRawCapture {
                Self.log.info("Raw server event: \(Self.rawText(data), privacy: .public)")
            }
            handle(decoded)
        case .state(let state):
            switch state {
            case .connected:
                break
            case .disconnected:
                break
            case .failed:
                fail("The live session connection failed.")
            case .closed:
                break
            case .connecting:
                break
            }
        case .failed(let message):
            fail(message)
        }
    }

    private func handle(_ event: LiveServerEvent) {
        Self.log.info("Server event: \(Self.describe(event), privacy: .public)")
        switch event {
        case .sessionCreated:
            sessionReady = true
            panel.updateStatus("Listening")
            Self.log.info("Live session ready")
        case .commands:
            let replies = speech.consume(event)
            if !replies.isEmpty {
                Self.log.info("Assistant reply received: \(replies.count) label(s)")
            }
            for reply in replies {
                enqueueSpeech(reply.text)
            }
            for id in event.cancelledCommandIDs where actionTracker.cancel(id) {
                Self.log.info("Service cancelled the running action")
                liveHands?.cancel()
            }
            for (commandID, command) in event.readyUpdates {
                guard let parsed = LiveComputerCommand.parse(command) else { continue }
                if case .confirm = parsed {
                    Self.log.info("Confirmation request answered by mode \(String(describing: self.confirmationMode), privacy: .public)")
                }
                if let action = parsed.resolvingConfirmation(confirmationMode) {
                    enqueueAction(action, commandID: commandID)
                }
            }
        case .serviceError(let error):
            fail(error.message)
        case .closed(let reason, _):
            fail(reason.map { "The live session ended: \($0)" } ?? "The live session ended.")
        case .labelUpdated, .safetyStarted, .safetyFinished, .accepted, .unknown:
            break
        }
    }

    private func enqueueSpeech(_ text: String) {
        let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return }
        // Show the label text immediately, then synthesize the spoken reply alongside it.
        panel.updateTranscript(trimmed, isFinal: true)
        if labelShownAt == nil || !io.voice.isSpeaking { labelShownAt = ProcessInfo.processInfo.systemUptime }
        let replies = speechQueue.receive(trimmed)
        if replies.isEmpty {
            Self.log.info("Label shown while the user is speaking; holding its speech until they stop")
        }
        for reply in replies {
            speak(reply)
        }
    }

    private func speak(_ text: String) {
        Self.log.info("Speaking assistant reply")
        cancelThinkingReset()
        panel.updateStatus("Speaking")
        panel.updateTranscript(text, isFinal: true)
        io.voice.speak(text)
    }

    private func listen(_ event: ListenerEvent, receivedAt: TimeInterval) {
        switch event {
        case .speech(.started(let time), _):
            Self.log.info("User speech started")
            cancelThinkingReset()
            panel.updateStatus("Listening")
            speechQueue.userSpeechStarted()
            if io.voice.isSpeaking { io.voice.stopSpeaking() }
            io.voice.acknowledgeSpeechStart(at: time)
        case .speech(.partial(let text), _):
            panel.updateTranscript(text, isFinal: false)
        case .speech(.ended(_, let text), _):
            Self.log.info("User speech ended")
            if let diagnostics = session?.diagnostics() {
                Self.log.info("WebRTC: \(diagnostics.messagesReceived) messages in, video \(diagnostics.videoFramesPushed) frames, audio queued \(diagnostics.audioQueuedFrames) delivered \(diagnostics.audioDeliveredFrames) dropped \(diagnostics.audioDroppedFrames)")
            }
            panel.updateTranscript(text, isFinal: true)
            let replies = speechQueue.userSpeechEnded()
            if replies.isEmpty { showThinking() }
            for reply in replies {
                speak(reply)
            }
        case .level(let level):
            panel.updateLevel(level)
        case .fragment, .utterance:
            break
        case .interrupted:
            speechQueue.interrupted()
            cancelThinkingReset()
            if io.voice.isSpeaking { io.voice.stopSpeaking() }
            panel.updateLevel(0)
            panel.updateStatus("Listening")
        case .microphoneLost(let error):
            speechQueue.interrupted()
            cancelThinkingReset()
            panel.updateStatus("Microphone unavailable")
            panel.updateTranscript("Microphone unavailable: \(error.localizedDescription)", isFinal: true)
        case .microphoneRestored:
            panel.updateStatus("Listening")
            panel.updateTranscript("Microphone restored", isFinal: true)
        }
    }

    private func voiceStartedSpeaking(heardAt: TimeInterval) {
        guard active else { return }
        if let shownAt = labelShownAt {
            labelShownAt = nil
            Self.log.info("Voice audible \(Int(((heardAt - shownAt) * 1000).rounded())) ms after its label was shown")
        }
        cancelThinkingReset()
        panel.updateStatus("Speaking")
    }

    private func voiceFinishedSpeaking() {
        guard active, !speechQueue.isUserSpeaking, speechQueue.pendingCount == 0 else { return }
        panel.updateStatus("Listening")
    }

    private func showThinking() {
        panel.updateStatus("Thinking…")
        thinkingReset?.cancel()
        thinkingReset = Task { [weak self] in
            try? await Task.sleep(for: .seconds(12))
            guard let self, !Task.isCancelled, self.active,
                  self.speechQueue.pendingCount == 0, !self.io.voice.isSpeaking else { return }
            self.panel.updateStatus("Listening")
        }
    }

    private func cancelThinkingReset() {
        thinkingReset?.cancel()
        thinkingReset = nil
    }

    private func enqueueAction(_ action: LiveComputerCommand, commandID: String?) {
        if actionTask == nil { startActionPipeline() }
        actionContinuation?.yield((commandID, action))
    }

    private func startActionPipeline() {
        guard actionTask == nil else { return }
        let (stream, continuation) = AsyncStream.makeStream(of: (commandID: String?, action: LiveComputerCommand).self)
        actionContinuation = continuation
        actionTask = Task { [weak self] in
            for await (commandID, action) in stream {
                guard let self, self.active, !Task.isCancelled else { break }
                guard self.actionTracker.start(commandID) else {
                    Self.log.info("Skipped an action the service cancelled")
                    continue
                }
                await self.liveHands?.perform(action)
                self.actionTracker.finish(commandID)
            }
        }
    }

    private func stopActionPipeline() {
        actionContinuation?.finish()
        actionContinuation = nil
        actionTask?.cancel()
        actionTask = nil
    }

    private func cancelActions(restart: Bool) {
        stopActionPipeline()
        actionTracker.reset()
        liveHands?.cancel()
        if restart, active, liveHands != nil { startActionPipeline() }
    }

    private func teardownActions() {
        stopActionPipeline()
        actionTracker.reset()
        liveHands?.cancel()
        liveHands = nil
        monitor.onTakeover = nil
        monitor.onRelease = nil
        monitor.stop()
        marks.tearDown()
    }

    private func handleTakeover() {
        Self.log.info("User took control; stopping current actions")
        cancelActions(restart: true)
    }

    private func handleRelease() {
        Self.log.info("User released control")
    }

    private final class LiveAudioTap: MicrophoneTap, @unchecked Sendable {
        private weak var session: LiveWebRTCSession?

        init(session: LiveWebRTCSession) {
            self.session = session
        }

        func receive(samples: [Float], sampleRate: Double, endTime: TimeInterval) {
            session?.enqueueMicrophone(samples: samples, sampleRate: sampleRate)
        }
    }

    private static func rawText(_ data: Data) -> String {
        let text = String(decoding: data, as: UTF8.self)
        return text.count > 4000 ? String(text.prefix(4000)) + "…" : text
    }

    private static func describe(_ event: LiveServerEvent) -> String {
        switch event {
        case .sessionCreated: return "session.created"
        case .commands(let updates):
            let parts = updates.map { update -> String in
                let op: String
                switch update.operation {
                case .begin: op = "begin"
                case .delta: op = "delta"
                case .ready: op = "ready"
                case .cancelled: op = "cancelled"
                case .other(let value): op = value
                }
                return "\(op):\(update.command?.type ?? "?")"
            }
            return "computer.commands [\(parts.joined(separator: ", "))]"
        case .labelUpdated: return "computer.label.updated"
        case .safetyStarted: return "computer.safety.started"
        case .safetyFinished(_, let outcome, _, _): return "computer.safety.finished \(outcome ?? "")"
        case .accepted: return "accepted"
        case .serviceError(let error): return "error \(error.code ?? "") \(error.message)"
        case .closed(let reason, _): return "closed \(reason ?? "")"
        case .unknown(let type, _): return "unknown \(type)"
        }
    }

    private func fail(_ message: String) {
        guard active, !reportedFailure else { return }
        reportedFailure = true
        active = false
        teardownActions()
        let clean = message.trimmingCharacters(in: .whitespacesAndNewlines)
        Self.log.error("Live session failed: \(clean, privacy: .public)")
        onFailure?(clean.isEmpty ? "The live session ended unexpectedly." : clean)
    }
}
