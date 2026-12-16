import Foundation

/// Notices when the service stays silent after the user stops speaking.
public struct LiveResponseWatchdog: Sendable {
    public let timeout: TimeInterval
    public private(set) var deadline: TimeInterval?

    public init(timeout: TimeInterval = 15) {
        self.timeout = timeout
    }

    public mutating func userSpeechStarted() {
        deadline = nil
    }

    public mutating func userSpeechEnded(at now: TimeInterval) {
        deadline = now + timeout
    }

    public mutating func serviceEventReceived() {
        deadline = nil
    }

    /// True once per silence: the deadline is cleared when it is reported.
    public mutating func isOverdue(at now: TimeInterval) -> Bool {
        guard let deadline, now >= deadline else { return false }
        self.deadline = nil
        return true
    }

    public mutating func reset() {
        deadline = nil
    }
}

/// Notices a connection that is fed screen frames but never encodes any of them.
public struct LiveVideoWatchdog: Sendable {
    public enum Verdict: Equatable, Sendable {
        case waiting
        case healthy
        case stalled
    }

    public let grace: TimeInterval
    public let minimumFrames: Int
    private var firstPushAt: TimeInterval?

    public init(grace: TimeInterval = 5, minimumFrames: Int = 5) {
        self.grace = grace
        self.minimumFrames = minimumFrames
    }

    public mutating func observe(framesPushed: Int, framesEncoded: Int?, at now: TimeInterval) -> Verdict {
        if let framesEncoded, framesEncoded > 0 { return .healthy }
        guard framesPushed > 0 else { return .waiting }
        let since = firstPushAt ?? now
        firstPushAt = since
        guard framesEncoded == 0, framesPushed >= minimumFrames, now - since >= grace else { return .waiting }
        return .stalled
    }
}

/// How many times, and how soon, a broken connection is replaced before the session gives up.
public struct LiveReconnectPolicy: Sendable {
    public let delays: [TimeInterval]
    public let stableAfter: TimeInterval
    public private(set) var attempt = 0
    private var connectedAt: TimeInterval?

    public init(delays: [TimeInterval] = [1, 2, 4], stableAfter: TimeInterval = 60) {
        self.delays = delays
        self.stableAfter = stableAfter
    }

    /// The wait before the next attempt, or nil when the attempts are used up. A connection that
    /// stayed up for `stableAfter` seconds restores the full budget.
    public mutating func nextDelay(at now: TimeInterval) -> TimeInterval? {
        if let connectedAt, now - connectedAt >= stableAfter { attempt = 0 }
        connectedAt = nil
        guard attempt < delays.count else { return nil }
        defer { attempt += 1 }
        return delays[attempt]
    }

    public mutating func connected(at now: TimeInterval) {
        connectedAt = now
    }

    public mutating func reset() {
        attempt = 0
        connectedAt = nil
    }
}

/// The command ids issued on the current connection; results for any other id are not reported.
public struct LiveCommandLedger: Sendable {
    private var ids: Set<String> = []

    public init() {}

    public mutating func issued(_ id: String) {
        ids.insert(id)
    }

    /// True when `id` was issued on this connection and has not been resolved yet.
    public mutating func resolve(_ id: String) -> Bool {
        ids.remove(id) != nil
    }

    public mutating func reset() {
        ids.removeAll()
    }
}
