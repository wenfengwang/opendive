import Foundation

/// Decides which captured frames are worth sending to the model.
///
/// A frame goes out when it differs from the last sent one (mean absolute difference of the
/// grayscale thumbnails above `threshold`), but never more than once per second. A forced frame
/// (after the user stops speaking or after an action) always goes out. An unchanged screen is
/// still resent every 10 s as a heartbeat so the model never works from a stale image for long.
public struct ChangeGate: Sendable {
    public static let minimumInterval: TimeInterval = 1
    public static let heartbeatInterval: TimeInterval = 10

    public let threshold: Double
    private var lastSent: [UInt8]?
    private var lastSentAt: TimeInterval = -.infinity

    public init(threshold: Double = 2.0) {
        self.threshold = threshold
    }

    public mutating func shouldSend(thumbnail: [UInt8], now: TimeInterval, force: Bool) -> Bool {
        if force || lastSent == nil || shouldSendUnforced(thumbnail, now: now) {
            lastSent = thumbnail
            lastSentAt = now
            return true
        }
        return false
    }

    private func shouldSendUnforced(_ thumbnail: [UInt8], now: TimeInterval) -> Bool {
        let elapsed = now - lastSentAt
        if elapsed < Self.minimumInterval { return false }
        if elapsed >= Self.heartbeatInterval { return true }
        guard let lastSent else { return true }
        return Self.meanAbsoluteDifference(lastSent, thumbnail) > threshold
    }

    /// Thumbnails of different sizes count as completely different.
    static func meanAbsoluteDifference(_ a: [UInt8], _ b: [UInt8]) -> Double {
        guard a.count == b.count, !a.isEmpty else { return .infinity }
        var total = 0
        for i in a.indices {
            total += abs(Int(a[i]) - Int(b[i]))
        }
        return Double(total) / Double(a.count)
    }
}

/// One encoded screen image ready to send to the model.
public struct ScreenFrame: Sendable {
    public var jpeg: Data
    public var geometry: FrameGeometry
    public var capturedAt: TimeInterval

    public init(jpeg: Data, geometry: FrameGeometry, capturedAt: TimeInterval) {
        self.jpeg = jpeg
        self.geometry = geometry
        self.capturedAt = capturedAt
    }
}
