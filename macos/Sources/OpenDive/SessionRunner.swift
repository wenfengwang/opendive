import AppKit
import ApplicationServices
import OpenDiveCore

@MainActor
final class SessionRunner {
    private let panel: PanelController
    private let gateway: GatewayClient
    private let io = VoiceIO()
    private let screen = ScreenCapturer()
    private let monitor = TakeoverMonitor()
    private let marks = MarkOverlay()
    private var requestFocus: MacHands.Focus?
    private lazy var hands = MacHands(takeover: monitor, marks: marks, observedFocus: { [weak self] in self?.requestFocus })
    private let countdown = ClickCountdown()
    private var engine: SessionEngine?
    private var events: Task<Void, Never>?
    private var timing: TimingLog?
    private var lastFrame: (ScreenFrame, [UInt8])?
    private var transcript = ""
    private var active = false
    private var approval = SpokenApproval()
    private var questionFrame: (ScreenFrame, [UInt8])?
    private var questionApp: pid_t?
    private var pointedTarget: ApprovalTarget?
    private var questionTarget: ApprovalTarget?
    private var approved = false
    private var currentApp: pid_t?
    private var requestApp: pid_t?

    init(panel: PanelController, configuration: GatewayConfiguration) {
        self.panel = panel
        gateway = GatewayClient(configuration: configuration)
    }

    func prepare() async throws {
        let models = try await gateway.models()
        try Task.checkCancellation()
        guard models.contains(where: {
            $0.id == gateway.configuration.model && $0.acceptsAudio && $0.inputModalities.contains("image")
        }) else {
            throw GatewayError.configurationRejected("Select a gateway model that accepts both images and audio.")
        }
        guard await Microphone.requestPermission() else { throw VoiceIOError.microphoneDenied }
        try Task.checkCancellation()
        _ = await UtteranceTranscriber.requestAuthorization()
        try Task.checkCancellation()
        guard CGPreflightScreenCaptureAccess() || CGRequestScreenCaptureAccess() else {
            throw GatewayError.configurationRejected("Allow Screen Recording in System Settings, then quit and relaunch OpenDive.")
        }
        try Task.checkCancellation()
        guard AXIsProcessTrustedWithOptions(["AXTrustedCheckOptionPrompt": true] as CFDictionary) else {
            throw GatewayError.configurationRejected("Allow Accessibility in System Settings, then start a session.")
        }
    }

    func start() async throws {
        try Task.checkCancellation()
        active = true
        if let support = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first {
            timing = try? TimingLog(directory: support.appendingPathComponent("OpenDive/sessions"))
        }
        engine = SessionEngine(
            responder: gateway, voice: io.voice,
            capture: { [weak self] in await self?.capture() },
            perform: { [weak self] command, frame in
                guard let self, self.active else { throw CancellationError() }
                return try await self.perform(command, frame: frame)
            },
            userInControl: { [weak self] in self?.monitor.userIsInControl ?? true },
            heldModifiers: { Self.modifiers() },
            onEvent: { [weak self] in self?.handle($0) }
        )
        engine?.timing = timing
        engine?.observeKeyboardFocus = { [weak self] in self?.requestFocus = MacHands.observeKeyboardFocus() }
        monitor.onTakeover = { [weak self] detectedAt, releasedAt in
            guard let self, self.active else { return }
            self.timing?.record(.takeover, at: detectedAt)
            if let releasedAt { self.timing?.record(.inputReleased, at: releasedAt) }
            self.resetApproval()
            self.engine?.takeover()
            self.countdown.cancel()
            self.marks.clear()
        }
        monitor.start()
        io.voice.onStartedSpeaking = { [weak self] time in
            Task { @MainActor in self?.timing?.record(.playbackStarted, at: time) }
        }
        try await screen.start { [weak self] frame, thumbnail in
            Task { @MainActor in
                guard let self, self.active else { return }
                self.countdown.observe(frame, thumbnail)
            }
        }
        try Task.checkCancellation()
        let (stream, sink) = AsyncStream.makeStream(of: (ListenerEvent, TimeInterval).self)
        events = Task { [weak self] in
            for await (event, receivedAt) in stream {
                guard let self, self.active, !Task.isCancelled else { break }
                self.listen(event, receivedAt: receivedAt)
            }
        }
        // Timestamp receipt on the listener queue so main-thread delays are not charged to VAD.
        try await io.start { event in sink.yield((event, ProcessInfo.processInfo.systemUptime)) }
        try Task.checkCancellation()
    }

    func stop() {
        active = false
        events?.cancel()
        events = nil
        engine?.stop()
        engine = nil
        gateway.invalidate()
        countdown.cancel()
        marks.tearDown()
        monitor.stop()
        screen.stop()
        lastFrame = nil
        requestFocus = nil
        io.voice.onStartedSpeaking = nil
        timing?.finish()
        timing = nil
    }

    func finish() async {
        screen.stop()
        await io.stop()
    }

    private func capture() async -> (ScreenFrame, [UInt8])? {
        guard active, !Task.isCancelled else { return nil }
        let app = NSWorkspace.shared.frontmostApplication?.processIdentifier
        let frame = await screen.captureNow()
        guard active, !Task.isCancelled, app == NSWorkspace.shared.frontmostApplication?.processIdentifier else { return nil }
        currentApp = app
        lastFrame = frame
        return frame
    }

    private func listen(_ event: ListenerEvent, receivedAt: TimeInterval) {
        switch event {
        case .speech(.started(let time), let mutedAt):
            let interrupting = mutedAt != nil || io.voice.isSpeaking
            pointedTarget = nil
            if io.voice.lastPlaybackEnd.map({ $0 <= time }) != true { resetApproval() }
            transcript = ""
            timing?.record(.speechStarted, at: time)
            if let mutedAt { timing?.record(.playbackMuted, at: mutedAt) }
            engine?.speechStarted()
            io.voice.acknowledgeSpeechStart(at: time)
            countdown.cancel()
            if interrupting { timing?.record(.bargeIn) }
        case .speech(.partial(let text), _):
            panel.updateTranscript(text, isFinal: false)
        case .speech(.ended(let time, let text), _):
            timing?.speechEnded(at: time, receivedAt: receivedAt)
            transcript = text
            panel.updateTranscript(text)
        case .utterance(let audio, let isFinal):
            approved = approval.answer(transcript, at: ProcessInfo.processInfo.systemUptime) && isFinal
            engine?.submit(audio, transcript: transcript)
            transcript = ""
        case .level(let level):
            panel.updateLevel(level)
        case .fragment:
            break
        case .interrupted:
            transcript = ""
            resetApproval()
            engine?.takeover()
            countdown.cancel()
            panel.updateLevel(0)
        case .microphoneLost(let error):
            resetApproval()
            engine?.takeover()
            countdown.cancel()
            panel.updateLevel(0)
            panel.updateTranscript(error.localizedDescription)
        case .microphoneRestored:
            panel.updateTranscript("Microphone reconnected")
        }
    }

    private func handle(_ event: SessionEvent) {
        guard active else { return }
        switch event {
        case .requestSent:
            requestApp = currentApp
        case .firstText: break
        case .speech(let text):
            if !approved {
                approval.asked(text, at: ProcessInfo.processInfo.systemUptime)
                questionTarget = pointedTarget.flatMap { $0.matches(text) ? $0 : nil }
                questionFrame = lastFrame
                questionApp = requestApp
            }
            panel.updateTranscript(text)
        case .action, .actionResult: break
        case .interrupted:
            requestFocus = nil
            timing?.record(.interrupted)
        case .idle: requestFocus = nil
        case .failure(let message):
            resetApproval()
            timing?.record(.failed)
            panel.updateTranscript(String(message.prefix(180)))
        }
    }

    private func resetApproval() {
        approval = SpokenApproval()
        approved = false
        questionFrame = nil
        questionApp = nil
        questionTarget = nil
        pointedTarget = nil
    }

    private func perform(_ command: SessionCommand, frame: ScreenFrame) async throws -> String {
        if case .cancelConfirmation = command {
            countdown.cancel()
            return "cancelled"
        }
        var dispatched = false
        var outcome: String?
        defer { timing?.actionEnded(command, dispatched: dispatched, result: outcome) }
        guard let baseline = lastFrame, baseline.0.geometry == frame.geometry else { return "stale frame" }
        let action: ComputerAction
        var early = false
        switch command {
        case .action(let requested):
            action = requested
            if requested.changesTheComputer { resetApproval() }
            switch requested {
            case .point, .circle, .clearMarks: resetApproval()
            default: break
            }
        case let .confirm(ms, x, y):
            let spot = frame.geometry.screenPoint(gridX: x, gridY: y)
            let target = ActionTarget.approvalTarget(x: x, y: y, in: frame)
            let autoClick = approved && questionApp != nil && questionApp == currentApp &&
                target != nil && questionTarget == target &&
                (questionFrame.map { SessionEngine.isFresh(command, from: $0, to: baseline) } ?? false)
            resetApproval()
            let result = try await countdown.wait(at: spot, command: command, frame: baseline,
                                                  milliseconds: ms, monitor: monitor, autoClick: autoClick)
            guard result != .cancelled else { return "stale or cancelled click" }
            early = result == .early
            timing?.record(.validationStarted, command: command)
            guard let fresh = await screen.captureNow() else { return "stale target" }
            if !Task.isCancelled { timing?.record(.validationReady, command: command) }
            guard SessionEngine.isFresh(command, from: baseline, to: fresh),
                  ActionTarget.approvalTarget(x: x, y: y, in: frame) == target else { return "stale target" }
            action = .click(x: x, y: y, button: .left, count: 1)
        case .cancelConfirmation:
            return "cancelled"
        }
        try Task.checkCancellation()
        guard active, !monitor.userIsInControl, Self.modifiers() == "none", requestApp == currentApp,
              currentApp == NSWorkspace.shared.frontmostApplication?.processIdentifier else { return "stale focus" }
        guard !SessionProtection.isRestricted(action) else {
            return "failed: use separate commands for navigation and a confirmed click to submit"
        }
        switch action {
        case let .click(x, y, _, _):
            let point = frame.geometry.screenPoint(gridX: x, gridY: y)
            if case .action = command, ActionTarget.needsConfirmation(at: point) {
                return "failed: ask for permission and use confirm for this button"
            }
            guard !ActionTarget.hitsOpenDive(point) else { return "failed: OpenDive covers the target" }
        case .drag(let x, let y, let endX, let endY):
            for point in [frame.geometry.screenPoint(gridX: x, gridY: y),
                          frame.geometry.screenPoint(gridX: endX, gridY: endY)] {
                guard !ActionTarget.needsConfirmation(at: point), !ActionTarget.hitsOpenDive(point) else {
                    return "failed: use a confirmed click or let the user take over"
                }
            }
        case .typeText, .pressKeys:
            guard let requestFocus, let field = try? requestFocus.requireTarget() else { return "stale keyboard focus" }
            guard ActionTarget.allowsKeyboard(action, on: field.raw) else { return "failed: protected input or uncertain focus" }
        default:
            break
        }
        try Task.checkCancellation()
        guard active, !monitor.userIsInControl, currentApp == NSWorkspace.shared.frontmostApplication?.processIdentifier
        else { return "stale focus" }
        dispatched = true
        timing?.record(.action, action: action)
        let result = try await hands.perform(action, geometry: frame.geometry)
        outcome = result
        if case .point(let x, let y, _) = action, result == "pointed" {
            pointedTarget = ActionTarget.approvalTarget(x: x, y: y, in: frame)
        }
        return early && result == "clicked" ? "clicked early" : result
    }

    private static func modifiers() -> String {
        let flags = CGEventSource.flagsState(.combinedSessionState)
        let names: [(CGEventFlags, String)] = [(.maskShift, "shift"), (.maskControl, "ctrl"),
                                                (.maskAlternate, "option"), (.maskCommand, "cmd")]
        let held = names.compactMap { flags.contains($0.0) ? $0.1 : nil }
        return held.isEmpty ? "none" : held.joined(separator: "+")
    }
}
