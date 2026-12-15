import Foundation

public enum SessionEvent: Equatable, Sendable {
    case requestSent
    case firstText
    case speech(String)
    case action(SessionCommand)
    case actionResult(String)
    case interrupted
    case idle
    case failure(String)
}

@MainActor
public final class SessionEngine {
    package var timing: TimingLog?
    package var observeKeyboardFocus: (@MainActor () -> Void)?
    static let maximumSteps = 12
    private static let maximumCommands = 8
    private let responder: any GatewayResponding
    private let voice: any VoiceOutput
    private let capture: @MainActor () async -> (ScreenFrame, [UInt8])?
    private let perform: @MainActor (SessionCommand, ScreenFrame) async throws -> String
    private let userInControl: @MainActor () -> Bool
    private let heldModifiers: @MainActor () -> String
    private let onEvent: @MainActor (SessionEvent) -> Void
    private let start = ProcessInfo.processInfo.systemUptime
    private var elapsed: TimeInterval { ProcessInfo.processInfo.systemUptime - start }
    private var conversation: GatewayConversation
    private var running: Task<Void, Never>?
    private var stopped = false
    private var interruption: String?
    private var roundTrip: TimeInterval = 0

    public init(
        responder: any GatewayResponding,
        voice: any VoiceOutput,
        capture: @escaping @MainActor () async -> (ScreenFrame, [UInt8])?,
        perform: @escaping @MainActor (SessionCommand, ScreenFrame) async throws -> String,
        userInControl: @escaping @MainActor () -> Bool,
        heldModifiers: @escaping @MainActor () -> String = { "none" },
        onEvent: @escaping @MainActor (SessionEvent) -> Void = { _ in }
    ) {
        self.responder = responder
        self.voice = voice
        self.capture = capture
        self.perform = perform
        self.userInControl = userInControl
        self.heldModifiers = heldModifiers
        self.onEvent = onEvent
        self.conversation = GatewayConversation(responder: responder, instructions: Persona.instructions())
    }

    public func speechStarted() {
        guard !stopped else { return }
        interrupt("the user spoke")
    }

    public func takeover() {
        guard !stopped else { return }
        interrupt("the user took the mouse or keyboard")
    }

    public func stop() {
        guard !stopped else { return }
        stopped = true
        running?.cancel()
        running = nil
        voice.stopSpeaking()
        Task { [conversation] in await conversation.reset() }
    }

    public func submit(_ utterance: Utterance, transcript: String) {
        guard !stopped, !utterance.pcm16.isEmpty else { return }
        speechStarted()
        running = Task { [weak self] in
            guard let self, !Task.isCancelled else { return }
            do {
                try await self.run(utterance, transcript: transcript)
            } catch {
                guard !Task.isCancelled else { return }
                self.resetConversation()
                self.onEvent(.failure(error.localizedDescription))
            }
            guard !Task.isCancelled else { return }
            self.running = nil
            self.onEvent(.idle)
        }
    }

    private func interrupt(_ reason: String) {
        guard running != nil || voice.isSpeaking else { return }
        interruption = reason
        if let running {
            running.cancel()
            self.running = nil
            resetConversation()
        }
        voice.stopSpeaking()
        onEvent(.interrupted)
    }

    // The session service requeues an abandoned response's inputs. Retire that chain before the
    // next utterance so a cancelled instruction cannot be replayed with the new request.
    private func resetConversation() {
        let retired = conversation
        conversation = GatewayConversation(responder: responder, instructions: Persona.instructions())
        Task { await retired.reset() }
    }

    private func run(_ utterance: Utterance, transcript: String) async throws {
        var results: [String] = []
        for step in 0..<Self.maximumSteps {
            try Task.checkCancellation()
            timing?.record(.captureStarted)
            observeKeyboardFocus?()
            try Task.checkCancellation()
            guard let snapshot = await capture(), Self.isRecent(snapshot.0) else {
                throw ToolError("OpenDive couldn't capture the screen. Check Screen Recording access.")
            }
            try Task.checkCancellation()
            timing?.record(.captureReady)
            let header = makeHeader(snapshot.0, results: results, transcript: step == 0 ? transcript : "")
            interruption = nil
            var input: [GatewayContent] = [.text(header), .jpeg(snapshot.0.jpeg, detail: .auto)]
            if step == 0 { input.append(.wav(utterance.wav)) }

            let sent = elapsed
            timing?.record(.requestSent)
            onEvent(.requestSent)
            try Task.checkCancellation()
            let finalObservation = results.contains { $0.hasPrefix("confirm ") }
            let stream = await conversation.respond([.user(input)])
            results = try await read(stream, sent: sent, snapshot: snapshot, finalObservation: finalObservation)
            guard !results.isEmpty else { return }
        }
        throw ToolError("OpenDive paused after \(Self.maximumSteps) steps. Ask to continue if needed.")
    }

    private func makeHeader(_ frame: ScreenFrame, results: [String], transcript: String) -> String {
        let now = Date()
        let seconds = elapsed
        let frameTime = max(0, seconds - max(0, now.timeIntervalSince1970 - frame.capturedAt))
        func format(_ time: TimeInterval) -> String {
            String(format: "%.3f", locale: Locale(identifier: "en_US_POSIX"), time)
        }
        var lines = [
            "Time: \(now.formatted(date: .long, time: .standard))",
            "Monotonic time: \(format(seconds))",
            "Frame time: \(format(frameTime))",
            "Round-trip: \(format(roundTrip))",
            "Held modifiers: \(heldModifiers())",
            "Confirmed commands: \(results.isEmpty ? "none" : results.joined(separator: " | "))",
        ]
        if let interruption { lines.append("Interrupted: \(interruption)") }
        lines.append("User: " + transcript.split(whereSeparator: \.isNewline).joined(separator: " "))
        return lines.joined(separator: "\n")
    }

    private func read(
        _ stream: AsyncThrowingStream<GatewayEvent, Error>, sent: TimeInterval,
        snapshot: (ScreenFrame, [UInt8]), finalObservation: Bool
    ) async throws -> [String] {
        var firstCreated = true
        var firstText = true
        var readiness = TimingLog.Readiness()
        var parser = StepParser()
        var results: [String] = []
        var blocked = false
        var needsFocusObservation = false
        var confirmation: (SessionCommand, String)?
        var completed = false
        for try await event in stream {
            try Task.checkCancellation()
            let outputs: [StepOutput]
            switch event {
            case .created:
                if firstCreated {
                    firstCreated = false
                    timing?.record(.responseCreated)
                }
                continue
            case .functionCall:
                throw GatewayError.malformedEvent("unexpected function call")
            case .textDelta(let text):
                if firstText {
                    firstText = false
                    roundTrip = elapsed - sent
                    timing?.record(.firstText)
                    onEvent(.firstText)
                }
                outputs = parser.append(text)
            case .completed(let completion):
                guard completion.status == "completed" else { throw GatewayError.streamEndedEarly }
                completed = true
                outputs = parser.finish()
            }

            if !blocked { readiness.observe(outputs, log: timing) }
            for output in outputs {
                try Task.checkCancellation()
                guard !blocked else { break }
                if case .speech(let text) = output {
                    voice.speak(text)
                    onEvent(.speech(text))
                    continue
                }
                if finalObservation {
                    timing?.record(.actionBlocked)
                    throw ToolError("OpenDive paused after the confirmation. Ask again to perform another action.")
                }
                guard results.count < Self.maximumCommands else {
                    timing?.record(.actionBlocked)
                    throw ToolError("OpenDive paused because the reply contained too many commands.")
                }
                switch output {
                case .speech: break
                case .invalid(let verb):
                    timing?.record(.actionBlocked)
                    results.append("\(verb): failed (invalid arguments)")
                    blocked = true
                case .waitUntil(let target):
                    let delay = max(0, target - elapsed)
                    if delay > Double(ToolCatalog.maxWaitMilliseconds) / 1000 {
                        timing?.record(.actionBlocked)
                        results.append("wait: failed (deadline too far away)")
                        blocked = true
                    } else {
                        try await Task.sleep(for: .seconds(delay))
                        results.append("wait until \(target): done")
                    }
                case let .command(command, line):
                    if case .cancelConfirmation = command {
                        confirmation = nil
                    } else if let pending = confirmation {
                        timing?.record(.actionBlocked, command: pending.0)
                        results.append("confirm: failed (unexpected command after pending click)")
                        blocked = true
                        continue
                    }
                    if case .confirm = command {
                        // Keep a pending click reversible through the last delta, including
                        // "confirm cancel" later in this same response.
                        confirmation = (command, line)
                        continue
                    }
                    // Apps may move focus asynchronously after clicks or navigation.
                    // Never type against the previous image while the new field settles.
                    switch command {
                    case .action(.typeText), .action(.pressKeys):
                        if needsFocusObservation {
                            timing?.record(.actionBlocked, command: command)
                            results.append("\(line): stale keyboard focus (observe again)")
                            blocked = true
                            continue
                        }
                        if case .action(.pressKeys(let keys)) = command {
                            needsFocusObservation = keys == ["cmd", "l"] || keys == ["cmd", "f"] ||
                                keys.contains { ["tab", "return", "escape"].contains($0) }
                        }
                    case .action(.click), .action(.drag), .action(.openApp), .action(.openURL):
                        needsFocusObservation = true
                    default: break
                    }
                    let result = try await execute(command, snapshot: snapshot)
                    results.append("\(line): \(result)")
                    blocked = result.hasPrefix("failed") || result.hasPrefix("stale") || command == .cancelConfirmation
                }
            }
        }
        try Task.checkCancellation()
        guard completed else { throw GatewayError.streamEndedEarly }
        if let (command, line) = confirmation, !blocked {
            let result = try await execute(command, snapshot: snapshot)
            results.append("\(line): \(result)")
        }
        return results
    }

    private func execute(_ command: SessionCommand, snapshot: (ScreenFrame, [UInt8])) async throws -> String {
        try Task.checkCancellation()
        if case .action(.wait(let ms)) = command {
            try await Task.sleep(for: .milliseconds(ms))
            return "waited \(ms) ms"
        }
        if command != .cancelConfirmation {
            try checkControl(for: command)
            timing?.record(.validationStarted, command: command)
            let current = await capture()
            try checkControl(for: command)
            if current != nil { timing?.record(.validationReady, command: command) }
            guard let current, Self.isFresh(command, from: snapshot, to: current) else {
                timing?.record(.actionBlocked, command: command)
                return "stale (screen changed or unavailable)"
            }
        }

        onEvent(.action(command))
        try Task.checkCancellation()
        let result: String
        do {
            result = try await perform(command, snapshot.0)
        } catch is CancellationError {
            try Task.checkCancellation()
            takeover()
            throw CancellationError()
        } catch {
            try Task.checkCancellation()
            result = "failed (\(error.localizedDescription))"
        }
        try Task.checkCancellation()
        if result.hasPrefix("paused") {
            takeover()
            throw CancellationError()
        }
        let summary = result.prefix(500).split(whereSeparator: \.isNewline).joined(separator: " ")
        onEvent(.actionResult(summary))
        return summary
    }

    private func checkControl(for command: SessionCommand) throws {
        try Task.checkCancellation()
        if userInControl() {
            timing?.record(.actionBlocked, command: command)
            takeover()
            throw CancellationError()
        }
    }
}
