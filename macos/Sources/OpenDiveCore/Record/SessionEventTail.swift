import Foundation

/// Reads a session's `events.jsonl` while it is being written, returning only the events added
/// since the last read. A line still being written is left for the next read.
public struct SessionEventTail: Sendable {
    public let file: URL
    private var offset: UInt64 = 0

    public init(file: URL) {
        self.file = file
    }

    public mutating func readNew() -> [SessionEvent] {
        guard let handle = try? FileHandle(forReadingFrom: file) else { return [] }
        defer { try? handle.close() }
        guard (try? handle.seek(toOffset: offset)) != nil,
              let data = try? handle.readToEnd(), let end = data.lastIndex(of: 0x0A) else { return [] }
        let complete = data[data.startIndex...end]
        offset += UInt64(complete.count)
        return complete.split(separator: 0x0A).compactMap { try? SessionEvent(jsonLine: Data($0)) }
    }
}
