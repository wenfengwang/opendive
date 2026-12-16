import Foundation

/// A finished or running session record read back from disk.
public struct SessionArchive: Sendable {
    public let directory: URL
    public let metadata: SessionMetadata
    public let events: [SessionEvent]

    public init(directory: URL) throws {
        self.directory = directory
        let metadataData = try Data(contentsOf: directory.appendingPathComponent("session.json"))
        metadata = try SessionMetadata.decoder().decode(SessionMetadata.self, from: metadataData)
        let lines = (try? String(contentsOf: directory.appendingPathComponent("events.jsonl"), encoding: .utf8)) ?? ""
        events = lines.split(separator: "\n").compactMap { try? SessionEvent(jsonLine: Data($0.utf8)) }
    }

    /// Session folders under `root`, newest first.
    public static func sessions(in root: URL) -> [URL] {
        let names = (try? FileManager.default.contentsOfDirectory(atPath: root.path)) ?? []
        return names
            .filter { FileManager.default.fileExists(atPath: root.appendingPathComponent($0).appendingPathComponent("session.json").path) }
            .sorted(by: >)
            .map { root.appendingPathComponent($0, isDirectory: true) }
    }
}

/// Keeps the session records within an age and size limit, deleting the oldest first.
public enum SessionRetention {
    public static let maximumAge: TimeInterval = 7 * 86_400
    public static let maximumBytes = 2_000_000_000

    public struct Entry: Equatable, Sendable {
        public let name: String
        public let startedAt: Date
        public let bytes: Int

        public init(name: String, startedAt: Date, bytes: Int) {
            self.name = name
            self.startedAt = startedAt
            self.bytes = bytes
        }
    }

    /// Names to delete, oldest first. Sessions in `keeping` are never deleted.
    public static func namesToRemove(
        _ entries: [Entry], now: Date, maximumAge: TimeInterval, maximumBytes: Int, keeping: Set<String>
    ) -> [String] {
        let oldestFirst = entries.sorted { $0.startedAt < $1.startedAt }
        var removed: [String] = []
        var total = entries.reduce(0) { $0 + $1.bytes }
        for entry in oldestFirst where !keeping.contains(entry.name) {
            if now.timeIntervalSince(entry.startedAt) > maximumAge || total > maximumBytes {
                removed.append(entry.name)
                total -= entry.bytes
            }
        }
        return removed
    }

    /// Deletes sessions under `root` beyond the limits, except `keeping`.
    public static func prune(root: URL, now: Date = Date(), keeping: Set<String> = []) {
        let manager = FileManager.default
        let entries: [Entry] = SessionArchive.sessions(in: root).compactMap { url in
            guard let data = try? Data(contentsOf: url.appendingPathComponent("session.json")),
                  let metadata = try? SessionMetadata.decoder().decode(SessionMetadata.self, from: data) else { return nil }
            return Entry(name: url.lastPathComponent, startedAt: metadata.startedAt, bytes: size(of: url))
        }
        for name in namesToRemove(entries, now: now, maximumAge: maximumAge, maximumBytes: maximumBytes, keeping: keeping) {
            try? manager.removeItem(at: root.appendingPathComponent(name, isDirectory: true))
        }
    }

    private static func size(of directory: URL) -> Int {
        let enumerator = FileManager.default.enumerator(at: directory, includingPropertiesForKeys: [.fileSizeKey])
        var total = 0
        while let url = enumerator?.nextObject() as? URL {
            total += (try? url.resourceValues(forKeys: [.fileSizeKey]).fileSize) ?? 0
        }
        return total
    }
}
