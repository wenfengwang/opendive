import Foundation

public final class TimingLog {
    public enum Event: String, Codable {
        case speechStarted, speechEnded, requestSent, firstText, playbackStarted
        case bargeIn, takeover, interrupted, action, actionFinished, failed, stopped
    }

    private struct Entry: Encodable {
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
        guard let file else { return }
        if event == .speechStarted { turn += 1 }
        let entry = Entry(event: event, turn: turn, ms: Int(((time - start) * 1000).rounded()),
                          action: action.map(Self.name))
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
}
