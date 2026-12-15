import Foundation

public final class TimingLog {
    public enum Event: String, Codable {
        case speechStarted, speechEnded, vadCommitted
        case captureStarted, captureReady, requestSent, responseCreated, firstText
        case commandReady, speechReady, playbackStarted
        case validationStarted, validationReady, action, actionBlocked, actionFinished, actionFailed
        case bargeIn, playbackMuted, takeover, inputReleased, interrupted, failed, stopped
    }

    struct Entry: Codable {
        let event: Event
        let turn: Int
        let ms: Int
        let action: String?
    }

    private let start: TimeInterval
    private var turn = 0
    private var file: FileHandle?
    private let encoder = JSONEncoder()

    public init(directory: URL, start: TimeInterval = ProcessInfo.processInfo.systemUptime) throws {
        let manager = FileManager.default
        try manager.createDirectory(at: directory, withIntermediateDirectories: true,
                                    attributes: [.posixPermissions: 0o700])
        let url = directory.appendingPathComponent(UUID().uuidString + ".jsonl")
        guard manager.createFile(atPath: url.path, contents: nil, attributes: [.posixPermissions: 0o600]) else {
            throw CocoaError(.fileWriteUnknown)
        }
        self.start = start
        self.file = try FileHandle(forWritingTo: url)
    }

    public func record(_ event: Event, at time: TimeInterval = ProcessInfo.processInfo.systemUptime,
                       action: ComputerAction? = nil) {
        write(event, at: time, label: action.map(Self.name))
    }

    package func speechEnded(at lastVoice: TimeInterval, receivedAt: TimeInterval) {
        record(.speechEnded, at: lastVoice)
        record(.vadCommitted, at: receivedAt)
    }

    package func record(_ event: Event, at time: TimeInterval = ProcessInfo.processInfo.systemUptime,
                        command: SessionCommand) {
        switch command {
        case .action(let action): record(event, at: time, action: action)
        case .confirm: write(event, at: time, label: "click")
        case .cancelConfirmation: record(event, at: time)
        }
    }

    /// Guards may reject a command before it ever reaches MacHands. Only a dispatched
    /// command with a successful return counts as a completed action.
    package func actionEnded(_ command: SessionCommand, dispatched: Bool, result: String?) {
        guard !Task.isCancelled else { return }
        if !dispatched {
            record(.actionBlocked, command: command)
        } else if let result, !result.hasPrefix("paused"), !result.hasPrefix("failed"), !result.hasPrefix("stale") {
            record(.actionFinished, command: command)
        } else {
            record(.actionFailed, command: command)
        }
    }

    private func write(_ event: Event, at time: TimeInterval, label: String?) {
        guard let file else { return }
        if event == .speechStarted { turn += 1 }
        let entry = Entry(event: event, turn: turn, ms: Int(((time - start) * 1000).rounded()),
                          action: label)
        do {
            var line = try encoder.encode(entry)
            line.append(0x0A)
            try file.write(contentsOf: line)
        } catch {
            try? file.close()
            self.file = nil
        }
    }

    public func finish(at time: TimeInterval = ProcessInfo.processInfo.systemUptime) {
        record(.stopped, at: time)
        try? file?.close()
        file = nil
    }

    private static func name(_ action: ComputerAction) -> String {
        switch action {
        case .click: "click"
        case .move: "move"
        case .drag: "drag"
        case .scroll: "scroll"
        case .typeText: "type"
        case .pressKeys: "press"
        case .openApp: "open"
        case .openURL: "url"
        case .point: "point"
        case .circle: "circle"
        case .clearMarks: "clear"
        case .wait: "wait"
        }
    }

    /// One delta can make both speech and a command available. Timestamp both before
    /// awaiting any side effects, even when the command occurs first in the delta.
    struct Readiness {
        private var command = false
        private var speech = false

        mutating func observe(_ outputs: [StepOutput], log: TimingLog?) {
            guard let log, !outputs.isEmpty, !command || !speech else { return }
            let now = ProcessInfo.processInfo.systemUptime
            for output in outputs {
                switch output {
                case .command(let value, _) where !command:
                    log.record(.commandReady, at: now, command: value)
                    command = true
                case .waitUntil where !command:
                    log.write(.commandReady, at: now, label: "wait")
                    command = true
                case .speech where !speech:
                    log.record(.speechReady, at: now)
                    speech = true
                default: break
                }
                if command && speech { break }
            }
        }
    }
}
