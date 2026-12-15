import Foundation

/// Queues spoken replies behind the user's current turn.
///
/// The model often emits a label while the user is still talking. Speaking it immediately would
/// talk over them, so replies wait until their speech ends; a new speech start drops anything
/// still waiting rather than replaying an interrupted answer.
public struct LiveSpeechQueue: Equatable, Sendable {
    public private(set) var isUserSpeaking = false
    private var pending: [String] = []

    public init() {}

    public var pendingCount: Int { pending.count }

    /// Marks the start of a user turn. Returns whether previously queued replies were discarded.
    @discardableResult
    public mutating func userSpeechStarted() -> Bool {
        isUserSpeaking = true
        let hadPending = !pending.isEmpty
        pending.removeAll()
        return hadPending
    }

    /// Marks the end of the user's turn and returns the replies held during it.
    public mutating func userSpeechEnded() -> [String] {
        isUserSpeaking = false
        let replies = pending
        pending.removeAll()
        return replies
    }

    /// Accepts a spoken label. Returns it immediately when the user is quiet, otherwise holds it.
    public mutating func receive(_ text: String) -> [String] {
        let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return [] }
        if isUserSpeaking {
            pending.append(trimmed)
            return []
        }
        return [trimmed]
    }

    /// Drops pending speech after an interruption or audio failure.
    public mutating func interrupted() {
        isUserSpeaking = false
        pending.removeAll()
    }

    public mutating func reset() {
        isUserSpeaking = false
        pending.removeAll()
    }
}
