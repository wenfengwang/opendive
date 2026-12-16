import Foundation

public struct SessionMetadata: Codable, Equatable, Sendable {
    public var appVersion: String
    public var osVersion: String
    public var startedAt: Date
    public var endedAt: Date?
    public var endReason: String?
    public var recordsContent: Bool
    public var settings: [String: String]

    public init(appVersion: String, osVersion: String, startedAt: Date, recordsContent: Bool = true, settings: [String: String] = [:]) {
        self.appVersion = appVersion
        self.osVersion = osVersion
        self.startedAt = startedAt
        self.recordsContent = recordsContent
        self.settings = settings
    }

    enum CodingKeys: String, CodingKey {
        case appVersion = "app_version"
        case osVersion = "os_version"
        case startedAt = "started_at"
        case endedAt = "ended_at"
        case endReason = "end_reason"
        case recordsContent = "records_content"
        case settings
    }

    /// The `session.json` in a session folder, or nil when it is missing or unreadable.
    public static func read(from directory: URL) -> SessionMetadata? {
        guard let data = try? Data(contentsOf: directory.appendingPathComponent("session.json")) else { return nil }
        return try? decoder().decode(SessionMetadata.self, from: data)
    }

    static func encoder() -> JSONEncoder {
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys, .withoutEscapingSlashes]
        encoder.dateEncodingStrategy = .custom { date, encoder in
            var container = encoder.singleValueContainer()
            try container.encode(SessionClock.string(from: date))
        }
        return encoder
    }

    static func decoder() -> JSONDecoder {
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .custom { decoder in
            let container = try decoder.singleValueContainer()
            let text = try container.decode(String.self)
            guard let date = SessionClock.date(from: text) else {
                throw DecodingError.dataCorruptedError(in: container, debugDescription: "Unreadable date \(text)")
            }
            return date
        }
        return decoder
    }
}

enum SessionClock {
    private static let fractional = Date.ISO8601FormatStyle(includingFractionalSeconds: true)
    private static let whole = Date.ISO8601FormatStyle()

    static func string(from date: Date) -> String { fractional.format(date) }
    static func date(from text: String) -> Date? { (try? fractional.parse(text)) ?? (try? whole.parse(text)) }
}

/// Writes one session's record: `session.json`, the `events.jsonl` timeline, and media files.
/// The folder and files are private to the user.
public final class SessionRecorder: @unchecked Sendable {
    public let directory: URL
    public let recordsContent: Bool

    private let lock = NSLock()
    private let uptime: () -> TimeInterval
    private let start: TimeInterval
    private var metadata: SessionMetadata
    private var file: FileHandle?
    private var seq = 0

    public static var defaultRoot: URL {
        let base = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first
            ?? URL(fileURLWithPath: NSHomeDirectory()).appendingPathComponent("Library/Application Support")
        return base.appendingPathComponent("OpenDive/sessions", isDirectory: true)
    }

    public static func directoryName(for date: Date, suffix: String) -> String {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.dateFormat = "yyyyMMdd-HHmmss"
        return formatter.string(from: date) + (suffix.isEmpty ? "" : "-" + suffix)
    }

    public init(
        root: URL,
        metadata: SessionMetadata,
        now: Date = Date(),
        uptime: @escaping () -> TimeInterval = { ProcessInfo.processInfo.systemUptime }
    ) throws {
        let manager = FileManager.default
        try manager.createDirectory(at: root, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
        let suffix = String(UUID().uuidString.replacingOccurrences(of: "-", with: "").prefix(8)).lowercased()
        let directory = root.appendingPathComponent(Self.directoryName(for: now, suffix: suffix), isDirectory: true)
        try manager.createDirectory(at: directory, withIntermediateDirectories: false, attributes: [.posixPermissions: 0o700])
        self.directory = directory
        self.metadata = metadata
        self.recordsContent = metadata.recordsContent
        self.uptime = uptime
        self.start = uptime()
        try Self.write(metadata, to: directory)
        let events = directory.appendingPathComponent("events.jsonl")
        guard manager.createFile(atPath: events.path, contents: nil, attributes: [.posixPermissions: 0o600]) else {
            throw CocoaError(.fileWriteUnknown)
        }
        file = try FileHandle(forWritingTo: events)
    }

    /// Time since the session started, on the clock its events use.
    public var elapsedMilliseconds: Int {
        Int(((uptime() - start) * 1000).rounded())
    }

    public func record(_ kind: String, _ meta: [String: LiveJSON] = [:], content: [String: LiveJSON] = [:]) {
        lock.withLock {
            guard let file else { return }
            seq += 1
            let event = SessionEvent(
                seq: seq,
                ms: elapsedMilliseconds,
                time: SessionClock.string(from: Date()),
                kind: kind,
                meta: meta,
                content: recordsContent ? content : nil
            )
            do {
                var line = try event.jsonLine()
                line.append(0x0A)
                try file.write(contentsOf: line)
            } catch {
                try? file.close()
                self.file = nil
            }
        }
    }

    /// Where to save a media file in this session, or nil when recording content is off.
    public func mediaURL(_ folder: String, _ name: String) -> URL? {
        guard recordsContent else { return nil }
        let folderURL = directory.appendingPathComponent(folder, isDirectory: true)
        try? FileManager.default.createDirectory(at: folderURL, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
        return folderURL.appendingPathComponent(name)
    }

    /// Saves a media file in this session. Returns its path inside the session folder, or nil when
    /// the record keeps no content or the file could not be written.
    public func writeMedia(_ data: Data, folder: String, name: String) -> String? {
        guard let url = mediaURL(folder, name),
              FileManager.default.createFile(atPath: url.path, contents: data, attributes: [.posixPermissions: 0o600])
        else { return nil }
        return folder + "/" + name
    }

    public func finish(reason: String, now: Date = Date()) {
        lock.withLock {
            guard let file else { return }
            try? file.close()
            self.file = nil
            metadata.endedAt = now
            metadata.endReason = reason
            try? Self.write(metadata, to: directory)
        }
    }

    private static func write(_ metadata: SessionMetadata, to directory: URL) throws {
        let url = directory.appendingPathComponent("session.json")
        let data = try SessionMetadata.encoder().encode(metadata)
        if FileManager.default.fileExists(atPath: url.path) {
            try data.write(to: url, options: .atomic)
            try FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: url.path)
        } else if !FileManager.default.createFile(atPath: url.path, contents: data, attributes: [.posixPermissions: 0o600]) {
            throw CocoaError(.fileWriteUnknown)
        }
    }
}
