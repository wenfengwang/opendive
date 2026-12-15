import Foundation

public struct BarTranscript: Equatable, Sendable {
    public static let duration: TimeInterval = 6
    public private(set) var updatedAt: TimeInterval = 0
    public private(set) var text = ""
    public private(set) var latest = ""
    private var settled = ""
    private var hasDraft = false
    private var followNewestWords = false

    public init() {}

    public func progress(at now: TimeInterval) -> Double {
        min(1, max(0, (now - updatedAt) / Self.duration))
    }

    public func offset(width: CGFloat, latestWidth: CGFloat, viewport: CGFloat, at now: TimeInterval) -> CGFloat {
        let visibleWidth = max(0, viewport - 10)
        let distance = followNewestWords ? visibleWidth : max(visibleWidth, latestWidth + 10)
        return distance * (1 - progress(at: now)) - width
    }

    // Each recognition callback replaces the entire draft. Only finalized words are appended.
    public mutating func update(_ words: String, isFinal: Bool = true, at now: TimeInterval) {
        if progress(at: now) == 1 { self = BarTranscript() }
        let line = words.split(whereSeparator: \.isWhitespace).joined(separator: " ")
        if line.isEmpty {
            if isFinal && hasDraft {
                settled = text
                hasDraft = false
            }
            return
        }

        latest = String(line.suffix(256))
        let combined = settled.isEmpty ? latest : settled + "   " + latest
        let next = String(combined.suffix(256))
        if next != text {
            text = next
            updatedAt = now
        }
        followNewestWords = hasDraft || !isFinal
        hasDraft = !isFinal
        if isFinal { settled = text }
    }
}
