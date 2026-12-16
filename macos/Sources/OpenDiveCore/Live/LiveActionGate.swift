import Foundation

public enum LiveCaptureTime {
    private static let ntpToUnixSeconds: TimeInterval = 2_208_988_800

    /// `input_video_capture_ntp_ms` is NTP time (since 1900) taken from this Mac's clock when
    /// the frame was captured.
    public static func date(ntpMilliseconds: Int64) -> Date {
        Date(timeIntervalSince1970: Double(ntpMilliseconds) / 1000 - ntpToUnixSeconds)
    }
}

/// Decides which service commands may run.
///
/// Taking the mouse or keyboard opens an interruption boundary: commands are refused while the
/// user is in control, and afterwards only commands decided from a frame captured after the user
/// let go may run. Earlier commands are never replayed.
///
/// A pointer press decided from a frame captured before the overlay's drawings last changed is
/// skipped too, since the drawings may now cover what the model meant to press.
public struct LiveActionGate: Sendable {
    private static let maximumCancelled = 256
    private var cancelled: Set<String> = []
    private var running: String?
    private var inControl = false
    private var releasedAt: Date?
    private var drawingsChangedAt: Date?

    public init() {}

    public var userIsInControl: Bool { inControl }

    /// Returns nil when the command may run, and marks it running.
    public mutating func admit(_ id: String?, capturedAt: Date?, pressesPointer: Bool = false) -> LiveSkipReason? {
        if let id, cancelled.remove(id) != nil { return .cancelledByService }
        if inControl { return .userInControl }
        if let releasedAt, let capturedAt, capturedAt < releasedAt { return .staleFrame }
        if pressesPointer, let drawingsChangedAt, let capturedAt, capturedAt < drawingsChangedAt { return .staleFrame }
        running = id
        return nil
    }

    /// `decidedAt` is the capture time of the frame the drawing was decided from, or when it was
    /// applied if unknown. Presses decided from that frame or later knew about the drawing.
    public mutating func drawingsChanged(decidedAt: Date) {
        drawingsChangedAt = max(drawingsChangedAt ?? decidedAt, decidedAt)
    }

    public mutating func finish(_ id: String?) {
        if running == id { running = nil }
    }

    /// Returns the id of the command that was running, which must be interrupted.
    public mutating func userTookControl() -> String? {
        inControl = true
        defer { running = nil }
        return running
    }

    public mutating func userReleasedControl(at date: Date) {
        inControl = false
        releasedAt = date
    }

    /// Marks `id` withdrawn by the service. Returns true when it is the command running now.
    public mutating func cancel(_ id: String) -> Bool {
        if running == id { return true }
        if cancelled.count >= Self.maximumCancelled { cancelled.removeAll() }
        cancelled.insert(id)
        return false
    }

    public mutating func reset() {
        cancelled.removeAll()
        running = nil
        inControl = false
        releasedAt = nil
        drawingsChangedAt = nil
    }
}
