import Foundation

/// Whether the user has the mouse or keyboard: they take control the moment physical input
/// arrives and give it back after `quietPeriod` without any.
public struct TakeoverTracker: Sendable {
    public static let quietPeriod: TimeInterval = 1.5

    public private(set) var userIsInControl = false
    private var lastInput: TimeInterval?

    public init() {}

    /// Records physical input. Returns true when this input took control from OpenDive.
    public mutating func physicalInput(at time: TimeInterval) -> Bool {
        lastInput = max(time, lastInput ?? time)
        guard !userIsInControl else { return false }
        userIsInControl = true
        return true
    }

    /// Returns true when control just went back to OpenDive.
    public mutating func check(at time: TimeInterval) -> Bool {
        guard userIsInControl, let deadline = releaseDeadline, time >= deadline else { return false }
        reset()
        return true
    }

    /// When control goes back to OpenDive if no more input arrives.
    public var releaseDeadline: TimeInterval? {
        guard userIsInControl, let lastInput else { return nil }
        return lastInput + Self.quietPeriod
    }

    public mutating func reset() {
        userIsInControl = false
        lastInput = nil
    }
}
