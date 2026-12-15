import Foundation

/// One session owns exactly one in-memory draft. No system input or capture.
public actor DraftHarness {
    public nonisolated let targetID: UUID
    public private(set) var snapshot = DraftSnapshot()

    private let model: any DraftModel
    private var selectedID: UUID?
    private var ownsDraft = true
    private var observers: [UUID: AsyncStream<DraftSnapshot>.Continuation] = [:]
    private var generation: UUID?
    private var receivedText = false
    private(set) var activeTask: Task<Void, Never>?

    public init(model: any DraftModel) {
        self.model = model
        targetID = UUID()
        selectedID = targetID
    }

    deinit {
        activeTask?.cancel()
        for observer in observers.values { observer.finish() }
    }

    /// A slow reader receives the latest complete snapshot, including the terminal state.
    public func updates() -> AsyncStream<DraftSnapshot> {
        let (stream, observer) = AsyncStream.makeStream(
            of: DraftSnapshot.self, bufferingPolicy: .bufferingNewest(1)
        )
        observer.yield(snapshot)
        guard snapshot.phase != .ended else {
            observer.finish()
            return stream
        }
        let id = UUID()
        observers[id] = observer
        observer.onTermination = { [weak self] _ in
            Task { await self?.removeObserver(id) }
        }
        return stream
    }

    public func start(_ instruction: String) {
        guard snapshot.phase == .ready, !instruction.allSatisfy(\.isWhitespace) else { return }
        snapshot.instruction = instruction
        run()
    }

    public func correct(_ instruction: String) {
        guard !instruction.allSatisfy(\.isWhitespace) else { return }
        switch snapshot.phase {
        case .running, .completed, .failed:
            snapshot.instruction = instruction
            run()
        case .paused, .takenOver:
            snapshot.instruction = instruction
            publish(snapshot.phase)
        default:
            return
        }
    }

    public func pause() {
        guard snapshot.phase == .running || snapshot.phase == .takenOver else { return }
        cancelGeneration()
        publish(.paused)
    }

    public func resume() {
        guard snapshot.phase == .paused else { return }
        run()
    }

    public func takeOver() {
        guard snapshot.phase == .running else { return }
        cancelGeneration()
        publish(.takenOver)
    }

    public func releaseControl() {
        guard snapshot.phase == .takenOver else { return }
        run()
    }

    /// A changed selection forces a pause. Re-selecting the draft alone cannot restart work.
    public func observeTarget(_ selectedID: UUID?) {
        guard snapshot.phase != .ended else { return }
        self.selectedID = selectedID
        if selectedID != targetID { pause() }
    }

    /// The prototype cannot identify ranges after a manual edit. Protect the entire draft.
    public func manualEdit(_ text: String) {
        guard selectedID == targetID else { return }
        switch snapshot.phase {
        case .ready, .stopped, .ended:
            return
        default:
            cancelGeneration()
            ownsDraft = false
            snapshot.draft = text
            publish(.needsInput)
        }
    }

    public func stop() {
        switch snapshot.phase {
        case .running, .paused, .takenOver, .needsInput:
            cancelGeneration()
            publish(.stopped)
        default:
            return
        }
    }

    public func endSession() {
        cancelGeneration()
        selectedID = nil
        snapshot = DraftSnapshot()
        publish(.ended)
        for observer in observers.values { observer.finish() }
        observers.removeAll()
    }

    private func run() {
        cancelGeneration()
        guard ownsDraft else { return publish(.needsInput) }
        guard selectedID == targetID else { return publish(.paused) }

        let id = UUID()
        generation = id
        receivedText = false
        let request = DraftRequest(instruction: snapshot.instruction, draft: snapshot.draft)
        publish(.running)

        // Keep the control actor responsive even if a model blocks before its first await.
        activeTask = Task.detached { [weak self, model] in
            do {
                try Task.checkCancellation()
                try await model.generate(request) { [weak self] chunk in
                    await self?.receive(chunk, from: id)
                }
                await self?.finish(id, succeeded: true)
            } catch {
                await self?.finish(id, succeeded: false)
            }
        }
    }

    private func cancelGeneration() {
        // Revoking the ID prevents even a non-cooperative model from committing another edit.
        generation = nil
        activeTask?.cancel()
        activeTask = nil
    }

    private func receive(_ chunk: String, from id: UUID) {
        guard generation == id, selectedID == targetID, ownsDraft, !chunk.isEmpty else { return }
        if !receivedText {
            snapshot.draft = ""
            receivedText = true
        }
        snapshot.draft.append(chunk)
        publish(.running)
    }

    private func finish(_ id: UUID, succeeded: Bool) {
        guard generation == id else { return }
        generation = nil
        activeTask = nil
        publish(succeeded && receivedText ? .completed : .failed)
    }

    private func publish(_ phase: DraftPhase) {
        snapshot.phase = phase
        for observer in observers.values { observer.yield(snapshot) }
    }

    private func removeObserver(_ id: UUID) {
        observers[id] = nil
    }
}
