import Foundation

/// Held under the voice state lock. Speech starts on the microphone queue, but the session
/// cancels the old reply on the main actor. No new audio may slip through between the two.
package struct PlaybackGate: Sendable {
    package private(set) var generation = 0
    package private(set) var scheduled = 0
    private var pendingOnset: TimeInterval?

    package init() {}

    package var isHeld: Bool { pendingOnset != nil }

    /// Reserve a buffer when the player is ready to schedule it, excluding warm-up and synthesis.
    package mutating func schedule(_ generation: Int) -> Bool {
        guard generation == self.generation, !isHeld else { return false }
        scheduled += 1
        return true
    }

    package mutating func played(_ generation: Int) {
        if generation == self.generation, scheduled > 0 { scheduled -= 1 }
    }

    /// Only the first onset with queued playback needs to mute. Acknowledgements arrive in
    /// order, so remembering just the latest onset also covers a backlog of multiple starts.
    package mutating func hold(at onset: TimeInterval) -> Bool {
        defer { pendingOnset = onset }
        return !isHeld && scheduled > 0
    }

    package mutating func acknowledge(at onset: TimeInterval) {
        if pendingOnset == onset { pendingOnset = nil }
    }

    package mutating func stop() {
        generation += 1
        scheduled = 0
    }

    /// After the listener has drained, its consumer may already have been cancelled.
    package mutating func endSession() {
        pendingOnset = nil
    }
}
