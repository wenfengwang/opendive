/// Text supplied to a model for one attempt on the same in-memory draft.
public struct DraftRequest: Sendable, Equatable {
    public let instruction: String
    public let draft: String

    public init(instruction: String, draft: String) {
        self.instruction = instruction
        self.draft = draft
    }
}

public protocol DraftModel: Sendable {
    /// Emit ordered text deltas, awaiting each one before emitting the next.
    /// The first nonempty delta begins a replacement of the agent-owned draft.
    func generate(
        _ request: DraftRequest,
        emit: @escaping @Sendable (String) async -> Void
    ) async throws
}

public enum DraftPhase: String, Sendable {
    case ready, running, paused, takenOver, needsInput, completed, stopped, failed, ended
}

public struct DraftSnapshot: Equatable, Sendable {
    public internal(set) var phase: DraftPhase = .ready
    public internal(set) var instruction = ""
    public internal(set) var draft = ""

    public init() {}
}
