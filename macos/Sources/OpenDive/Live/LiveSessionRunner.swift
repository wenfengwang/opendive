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

    var onFailure: ((String) -> Void)?
    /// The assistant asked to end the session; handled like the user pressing Stop.
    var onEndRequested: (() -> Void)?
    /// Other OpenDive windows on screen, shown in the model's video like the session bar.
    var extraWindows: () -> [Int] = { [] }

    var recordDirectory: URL? { recorder?.directory }

    private let panel: PanelController
    private let auth: ChatGPTAuth
    private let io: VoiceIO
    private let monitor = TakeoverMonitor()
    private let presenter: LiveReplyPresenter
    private var pipeline: LiveActionPipeline?
    private var router: LiveEventRouter?
    private var overlay: LiveOverlay?
    private var session: LiveWebRTCSession?
    private var capture: LiveScreenCapture?
    private var audioTap: LiveAudioTap?
    private var events: Task<Void, Never>?
    private var recorder: SessionRecorder?
    private var speech: SessionSpeechRecorder?
    private let transcriber: SpeechTranscriber
    private var utterance = 0
    private var interruption = LiveInterruptionNotice()
    private var active = false
    private var reportedFailure = false

    init(panel: PanelController, auth: ChatGPTAuth) {
        self.panel = panel
        self.auth = auth
        let credentials = OpenAIVoiceCredentials(auth: auth)
        let io = VoiceIO(voiceFactory: { host, playback in
            OpenAIVoice(host: host, playback: playback, credentials: credentials)
        })
        self.io = io
        presenter = LiveReplyPresenter(panel: panel, voice: io.voice)
        transcriber = SpeechTranscriber(transport: ChatGPTURLSessionTransport()) {
            try await credentials.token(preferences: OpenAIVoicePreferences.load())
        }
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
        let preferences = LiveSessionPreferences.load()
        let confirmationMode = preferences.confirmationMode
        Self.log.info("Starting live session (speaking: \(preferences.speakingMode.rawValue, privacy: .public))")
        active = true
        reportedFailure = false
        presenter.reset()
        presenter.speaksReplies = preferences.speakingMode == .proactive
        presenter.connecting()
        let recorder = Self.makeRecorder(preferences)
        self.recorder = recorder
        speech = recorder.map { [transcriber] in
            SessionSpeechRecorder(recorder: $0) { wav in try await transcriber.transcribe(wav: wav) }
        }
        utterance = 0
        interruption.reset()
        recorder?.record(SessionEventKind.sessionStarted, [
            "speaking_mode": .string(preferences.speakingMode.rawValue),
            "records_content": .bool(preferences.recordsSessions),
        ])

        let target = await LiveScreenCapture.targetSize(maxLongEdge: 1280) ?? (width: 1280, height: 720)
        let capture = LiveScreenCapture(targetWidth: target.width, targetHeight: target.height, fps: LiveScreenCapture.defaultFPS)
        capture.onError = { [weak self] message in
            Task { @MainActor in self?.fail(message) }
        }
        self.capture = capture

        let executor = LiveInputExecutor(
            takeover: monitor,
            geometry: { [weak capture] in capture?.geometry },
            guardsSensitiveControls: confirmationMode != .autoApprove
        )
        let pipeline = LiveActionPipeline(executor: executor, confirmationMode: confirmationMode)
        let overlay = LiveOverlay(geometry: { [weak capture] in capture?.geometry })
        overlay.onWindowsChanged = { [weak self] in self?.showOwnWindowsInVideo() }
        overlay.open()
        self.overlay = overlay
        executor.onPointer = { [weak overlay] activity in overlay?.showPointer(activity) }
        let router = LiveEventRouter(presenter: presenter, pipeline: pipeline, overlay: overlay)
        router.onReady = { [weak self] in
            Self.log.info("Live session ready")
            self?.recorder?.record(SessionEventKind.sessionReady)
            self?.presenter.ready()
        }
        router.onFailure = { [weak self] message in self?.fail(message) }
        router.onNotice = { [weak self] message in self?.presenter.notice(message) }
        pipeline.onResult = { [weak self] result in self?.report(result) }
        router.onResult = { [weak self] result in self?.report(result) }
        pipeline.onEndRequested = { [weak self] in self?.assistantEndedSession() }
        pipeline.recorder = recorder
        router.recorder = recorder
        let frames = recorder.flatMap { $0.recordsContent ? SessionFrameRecorder(recorder: $0) : nil }
        let encoder = frames.map { _ in LiveFrameEncoder() }
        pipeline.frames = frames
        router.frames = frames
        presenter.recorder = recorder
        self.pipeline = pipeline
        self.router = router

        let session = LiveWebRTCSession(
            configuration: LiveWebRTCConfiguration(
                context: LiveSessionContext.instructions(speakingMode: preferences.speakingMode),
                videoWidth: target.width,
                videoHeight: target.height,
                videoFPS: LiveScreenCapture.defaultFPS,
                minBitrateBps: 250_000,
                currentBitrateBps: 1_000_000,
                maxBitrateBps: 2_500_000
            ),
            tokenProvider: { [auth] forceRefresh in try await auth.accessToken(forceRefresh: forceRefresh) },
            eventHandler: { [weak self] event in
                Task { @MainActor in self?.handle(event) }
            }
        )
        self.session = session
        let tap = LiveAudioTap(session: session)
        audioTap = tap
        io.setLiveTap(tap)

        do {
            try await capture.start { [weak session] pixelBuffer, timestamp in
                session?.pushVideoFrame(pixelBuffer, timestampNs: timestamp)
                let now = Date()
                guard let frames, let encoder, let recorder, frames.wantsFrame(at: now),
                      let jpeg = encoder.jpeg(from: pixelBuffer) else { return }
                frames.add(jpeg, at: now, ms: recorder.elapsedMilliseconds)
            }
            showOwnWindowsInVideo()
            try Task.checkCancellation()

            let (stream, sink) = AsyncStream.makeStream(of: ListenerEvent.self)
            events = Task { [weak self] in
                for await event in stream {
                    guard let self, self.active, !Task.isCancelled else { break }
                    self.listen(event)
                }
            }
            try await io.start(warmsVoice: presenter.speaksReplies) { event in sink.yield(event) }
            io.voice.onStartedSpeaking = { [weak self] heardAt in
                Task { @MainActor in self?.presenter.voiceStarted(heardAt: heardAt) }
            }
            io.voice.onFinishedSpeaking = { [weak self] in
                Task { @MainActor in self?.presenter.voiceFinished() }
            }
            try Task.checkCancellation()

            monitor.onTakeover = { [weak self] _, _ in
                Task { @MainActor in self?.userTookControl() }
            }
            monitor.onRelease = { [weak self] in
                Task { @MainActor in self?.userReleasedControl() }
            }
            _ = monitor.start()
            pipeline.start()

            _ = try await session.start()
            Self.log.info("Live session connected")
            try Task.checkCancellation()
        } catch {
            Self.log.error("Live session start failed: \(error.localizedDescription, privacy: .public)")
            active = false
            endRecord(reason: "start_failed", message: error.localizedDescription)
            teardown()
            presenter.reset()
            throw error
        }
    }

    func stop() {
        Self.log.info("Stopping live session")
        active = false
        endRecord(reason: "stopped")
        teardown()
        presenter.reset()
    }

    func finish() async {
        endRecord(reason: "app_quit", waitsForTranscripts: false)
        teardown()
        await io.stop()
    }

    // MARK: - Events

    private func handle(_ event: LiveSessionEvent) {
        guard active else { return }
        switch event {
        case .message(let data):
            router?.route(data)
        case .state(.failed):
            fail("The live session connection failed.")
        case .failed(let message):
            fail(message)
        case .dataChannelOpened, .state:
            break
        }
    }

    private func listen(_ event: ListenerEvent) {
        switch event {
        case .speech(.started(let onset), _):
            Self.log.info("User speech started")
            utterance += 1
            recorder?.record(SessionEventKind.userSpeechStarted, ["utterance": .number(Double(utterance))])
            presenter.userSpeechStarted(at: onset)
        case .speech(.ended, _):
            Self.log.info("User speech ended")
            recorder?.record(SessionEventKind.userSpeechEnded, ["utterance": .number(Double(utterance))])
            logMedia(reason: "speech ended")
            presenter.userSpeechEnded()
        case .level(let level):
            presenter.level(level)
        case .utterance(let spoken):
            speech?.add(spoken, number: utterance)
        case .interrupted:
            recorder?.record(SessionEventKind.notice, ["what": .string("audio interrupted")])
            presenter.audioInterrupted()
        case .microphoneLost(let error):
            recorder?.record(SessionEventKind.notice, ["what": .string("microphone lost"), "message": .string(error.localizedDescription)])
            presenter.microphoneLost(error)
        case .microphoneRestored:
            recorder?.record(SessionEventKind.notice, ["what": .string("microphone restored")])
            presenter.microphoneRestored()
        }
    }

    func showOwnWindowsInVideo() {
        capture?.include(windows: [panel.barWindow.windowNumber] + (overlay?.windowNumbers ?? []) + extraWindows())
    }

    private func report(_ result: LiveCommandResult) {
        interruption.observe(result)
        guard let session else { return }
        do {
            let eventID = try session.send(.commandResults([result]))
            var meta = result.recordMeta
            meta["type"] = .string("computer.command.results")
            meta["event_id"] = .string(eventID)
            recorder?.record(SessionEventKind.clientMessage, meta)
        } catch {
            Self.log.error("Could not report a command result: \(error.localizedDescription, privacy: .public)")
            recorder?.record(SessionEventKind.notice, ["what": .string("could not report a result"), "command_id": .string(result.commandID)])
        }
    }

    private func assistantEndedSession() {
        guard active else { return }
        Self.log.info("Assistant asked to end the session")
        recorder?.record(SessionEventKind.notice, ["what": .string("assistant ended the session")])
        // Closing the peer connection at once can drop the command result still queued on the
        // data channel, so the session ends after a short grace period.
        Task { [weak self] in
            try? await Task.sleep(for: .milliseconds(250))
            guard let self, self.active else { return }
            self.onEndRequested?()
        }
    }

    private func logMedia(reason: String) {
        guard let session else { return }
        let diagnostics = session.diagnostics()
        let recorder = recorder
        Task {
            let report = await session.mediaReport()
            Self.log.info("Media (\(reason, privacy: .public)): \(diagnostics.messagesReceived) messages in, \(diagnostics.videoFramesPushed) frames pushed; \(report, privacy: .public)")
            recorder?.record(SessionEventKind.mediaStats, [
                "reason": .string(reason),
                "messages_in": .number(Double(diagnostics.messagesReceived)),
                "frames_pushed": .number(Double(diagnostics.videoFramesPushed)),
                "summary": .string(report),
            ])
        }
    }

    private func userTookControl() {
        guard active else { return }
        Self.log.info("User took control; pausing actions")
        recorder?.record(SessionEventKind.takeoverBegan)
        pipeline?.userTookControl()
        overlay?.hidePointer()
        presenter.userTookControl()
    }

    private func userReleasedControl() {
        guard active else { return }
        Self.log.info("User released control")
        recorder?.record(SessionEventKind.takeoverEnded)
        pipeline?.userReleasedControl(at: Date())
        presenter.userReleasedControl()
        if let text = interruption.userReleasedControl() { sendText(text) }
    }

    private func sendText(_ text: String) {
        guard let session else { return }
        do {
            let eventID = try session.send(.textAppend(text))
            recorder?.record(SessionEventKind.clientMessage, [
                "type": .string("input.text.append"),
                "event_id": .string(eventID),
            ], content: ["text": .string(text)])
        } catch {
            Self.log.error("Could not send a text message: \(error.localizedDescription, privacy: .public)")
            recorder?.record(SessionEventKind.notice, ["what": .string("could not send a text message")])
        }
    }

    // MARK: - Teardown

    private func teardown() {
        events?.cancel()
        events = nil
        pipeline?.stop()
        pipeline = nil
        router?.reset()
        router = nil
        overlay?.close()
        overlay = nil
        monitor.onTakeover = nil
        monitor.onRelease = nil
        monitor.stop()
        io.setLiveTap(nil)
        audioTap = nil
        io.voice.onStartedSpeaking = nil
        io.voice.onFinishedSpeaking = nil
        io.voice.stopSpeaking()
        if let session {
            let diagnostics = session.diagnostics()
            Self.log.info("Live session summary: videoFrames=\(diagnostics.videoFramesPushed) messages=\(diagnostics.messagesReceived) audioQueued=\(diagnostics.audioQueuedFrames) audioDelivered=\(diagnostics.audioDeliveredFrames) audioDropped=\(diagnostics.audioDroppedFrames)")
        }
        session?.stop()
        session = nil
        capture?.onError = nil
        capture?.stop()
        capture = nil
        recorder = nil
        speech = nil
    }

    private func endRecord(reason: String, message: String? = nil, waitsForTranscripts: Bool = true) {
        guard let recorder else { return }
        var meta: [String: LiveJSON] = ["reason": .string(reason)]
        if let message { meta["message"] = .string(message) }
        recorder.record(SessionEventKind.sessionEnded, meta)
        self.recorder = nil
        let speech = speech
        self.speech = nil
        let ended = Date()
        guard let speech, waitsForTranscripts else {
            recorder.finish(reason: reason, now: ended)
            return
        }
        Task {
            await speech.drain(timeout: .seconds(20))
            recorder.finish(reason: reason, now: ended)
        }
    }

    private static func makeRecorder(_ preferences: LiveSessionPreferences) -> SessionRecorder? {
        let info = Bundle.main.infoDictionary
        let version = "\(info?["CFBundleShortVersionString"] as? String ?? "dev") (\(info?["CFBundleVersion"] as? String ?? "0"))"
        let system = ProcessInfo.processInfo.operatingSystemVersion
        let voice = OpenAIVoicePreferences.load()
        let metadata = SessionMetadata(
            appVersion: version,
            osVersion: "\(system.majorVersion).\(system.minorVersion).\(system.patchVersion)",
            startedAt: Date(),
            recordsContent: preferences.recordsSessions,
            settings: [
                "speaking_mode": preferences.speakingMode.rawValue,
                "confirmation_mode": String(describing: preferences.confirmationMode),
                "voice_model": voice.model,
                "voice": voice.voice,
            ]
        )
        do {
            let recorder = try SessionRecorder(root: SessionRecorder.defaultRoot, metadata: metadata)
            let keep = recorder.directory.lastPathComponent
            Task.detached(priority: .utility) {
                SessionRetention.prune(root: SessionRecorder.defaultRoot, keeping: [keep])
            }
            log.info("Recording the session to \(recorder.directory.path, privacy: .public)")
            return recorder
        } catch {
            log.error("Could not create a session record: \(error.localizedDescription, privacy: .public)")
            return nil
        }
    }

    private func fail(_ message: String) {
        guard active, !reportedFailure else { return }
        reportedFailure = true
        active = false
        let clean = message.trimmingCharacters(in: .whitespacesAndNewlines)
        endRecord(reason: "failed", message: clean)
        teardown()
        Self.log.error("Live session failed: \(clean, privacy: .public)")
        onFailure?(clean.isEmpty ? "The live session ended unexpectedly." : clean)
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
}
