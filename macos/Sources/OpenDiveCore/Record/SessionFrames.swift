import Foundation

/// Keeps a session's recent screen pictures and saves some of them to its record
/// under `frames/`: one every two seconds, and on request the one closest to when a command was
/// decided. Files are named by their time in the session, in milliseconds.
public final class SessionFrameRecorder: @unchecked Sendable {
    public static let sampleInterval: TimeInterval = 0.5
    /// The model can take 20 s to act on a picture, so pictures are kept a little longer than that.
    public static let keptDuration: TimeInterval = 30
    public static let savedInterval: TimeInterval = 2
    public static let matchTolerance: TimeInterval = 1

    private struct Frame {
        let date: Date
        let ms: Int
        let jpeg: Data
        var path: String?
    }

    private let recorder: SessionRecorder
    private let lock = NSLock()
    private var frames: [Frame] = []
    private var lastSaved: Date?

    public init(recorder: SessionRecorder) {
        self.recorder = recorder
    }

    /// Whether a picture taken at `date` would be kept, so callers only encode the ones that are.
    public func wantsFrame(at date: Date) -> Bool {
        guard recorder.recordsContent else { return false }
        return lock.withLock {
            guard let last = frames.last else { return true }
            return date.timeIntervalSince(last.date) >= Self.sampleInterval
        }
    }

    public func add(_ jpeg: Data, at date: Date, ms: Int) {
        guard recorder.recordsContent else { return }
        lock.withLock {
            frames.append(Frame(date: date, ms: ms, jpeg: jpeg))
            frames.removeAll { date.timeIntervalSince($0.date) > Self.keptDuration }
            if lastSaved.map({ date.timeIntervalSince($0) >= Self.savedInterval }) ?? true {
                lastSaved = date
                _ = save(frames.count - 1)
            }
        }
    }

    /// The path of the kept picture closest to `date`, saving it first if needed. Nil when no
    /// picture is within a second of it.
    public func path(closestTo date: Date) -> String? {
        lock.withLock {
            let distances = frames.map { abs($0.date.timeIntervalSince(date)) }
            guard let best = distances.indices.min(by: { distances[$0] < distances[$1] }),
                  distances[best] <= Self.matchTolerance else { return nil }
            return save(best)
        }
    }

    private func save(_ index: Int) -> String? {
        if let path = frames[index].path { return path }
        let path = recorder.writeMedia(frames[index].jpeg, folder: "frames", name: String(format: "%08d.jpg", frames[index].ms))
        frames[index].path = path
        return path
    }
}
