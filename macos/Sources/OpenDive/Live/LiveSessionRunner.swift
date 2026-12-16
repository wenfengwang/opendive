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
        let router = LiveEventRouter(presenter: presenter, pipeline: pipeline, overlay: overlay)
        router.onReady = { [weak self] in
            Self.log.info("Live session ready")
            self?.presenter.ready()
        }
        router.onFailure = { [weak self] message in self?.fail(message) }
        router.onNotice = { [weak self] message in self?.presenter.notice(message) }
        pipeline.onResult = { [weak self] result in self?.report(result) }
        router.onResult = { [weak self] result in self?.report(result) }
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
            teardown()
            presenter.reset()
            throw error
        }
    }

    func stop() {
        Self.log.info("Stopping live session")
        active = false
        teardown()
        presenter.reset()
    }

    func finish() async {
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
            presenter.userSpeechStarted(at: onset)
        case .speech(.ended, _):
            Self.log.info("User speech ended")
            logMedia(reason: "speech ended")
            presenter.userSpeechEnded()
        case .level(let level):
            presenter.level(level)
        case .utterance:
            break
        case .interrupted:
            presenter.audioInterrupted()
        case .microphoneLost(let error):
            presenter.microphoneLost(error)
        case .microphoneRestored:
            presenter.microphoneRestored()
        }
    }

    private func showOwnWindowsInVideo() {
        capture?.include(windows: [panel.barWindow.windowNumber] + (overlay?.windowNumbers ?? []))
    }

    private func report(_ result: LiveCommandResult) {
        guard let session else { return }
        do {
            try session.send(.commandResults([result]))
        } catch {
            Self.log.error("Could not report a command result: \(error.localizedDescription, privacy: .public)")
        }
    }

    private func logMedia(reason: String) {
        guard let session else { return }
        let diagnostics = session.diagnostics()
        Task {
            let report = await session.mediaReport()
            Self.log.info("Media (\(reason, privacy: .public)): \(diagnostics.messagesReceived) messages in, \(diagnostics.videoFramesPushed) frames pushed; \(report, privacy: .public)")
        }
    }

    private func userTookControl() {
        guard active else { return }
        Self.log.info("User took control; pausing actions")
        pipeline?.userTookControl()
        presenter.userTookControl()
    }

    private func userReleasedControl() {
        guard active else { return }
        Self.log.info("User released control")
        pipeline?.userReleasedControl(at: Date())
        presenter.userReleasedControl()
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
    }

    private func fail(_ message: String) {
        guard active, !reportedFailure else { return }
        reportedFailure = true
        active = false
        teardown()
        let clean = message.trimmingCharacters(in: .whitespacesAndNewlines)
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
