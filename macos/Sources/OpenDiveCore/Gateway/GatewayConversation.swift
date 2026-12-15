import Foundation

/// One session's `previous_response_id` chain.
///
/// - `stage` adds input (frames, audio fragments) to the chain without a reply, one request at a
///   time; input that arrives meanwhile is batched into the next stage. Nothing is sent on its own
///   while a reply is generating: it waits for the next step, as the spec requires.
/// - `respond` asks for a reply. It never waits for a stage still in flight: that stage is
///   abandoned and its items travel inline, chained on the last finished response.
/// - A new `respond`, `cancelReply` or `reset` cancels the reply in flight; its stream ends and late
///   events are dropped. Input of a reply that did not complete stays queued for the next step.
/// - If the gateway forgot the chain before any output, retry once on a fresh chain.
///   A missing-chain error after output ends the reply without replaying its input.
public actor GatewayConversation {
    /// Queued frames beyond this are dropped oldest first while the gateway is unreachable.
    /// Audio and function outputs are never dropped.
    static let maxQueuedItems = 16

    private let responder: any GatewayResponding
    private let instructions: String
    private let tools: [GatewayFunctionTool]

    /// The last response that finished; the next request chains on it.
    public private(set) var headID: String?
    private var pending: [GatewayInputItem] = []
    private var staging: Staging?
    private var reply: Reply?
    private var generation = 0

    private struct Staging {
        let generation: Int
        let items: [GatewayInputItem]
        let task: Task<Void, Never>
    }

    private struct Reply {
        let generation: Int
        let items: [GatewayInputItem]
        let task: Task<Void, Never>
        let continuation: AsyncThrowingStream<GatewayEvent, Error>.Continuation
        let gate: ReplyGate
    }

    public init(responder: any GatewayResponding, instructions: String, tools: [GatewayFunctionTool] = []) {
        self.responder = responder
        self.instructions = instructions
        self.tools = tools
    }

    /// Input that is not yet part of a finished response.
    public var unsentItemCount: Int {
        pending.count + (staging?.items.count ?? 0) + (reply?.items.count ?? 0)
    }

    public var isReplying: Bool { reply != nil }

    /// Sends input ahead of the reply. Each stage is a full upstream request (billed for the whole
    /// chain, uncached), so stage what the next reply will need while the user is speaking, not
    /// every idle frame.
    public func stage(_ items: [GatewayInputItem]) {
        guard !items.isEmpty else { return }
        pending += items
        trimPending()
        startStagingIfIdle()
    }

    /// Queues input for the next stage or reply without sending anything (e.g. idle frames).
    public func enqueue(_ items: [GatewayInputItem]) {
        pending += items
        trimPending()
    }

    public func respond(_ items: [GatewayInputItem]) -> AsyncThrowingStream<GatewayEvent, Error> {
        let carried = abandonReply() + abandonStaging()
        let input = carried + pending + items
        pending = []
        generation += 1
        let current = generation

        let (events, continuation) = AsyncThrowingStream.makeStream(of: GatewayEvent.self)
        let gate = ReplyGate(events)
        let task = Task { await self.runReply(generation: current, input: input) }
        reply = Reply(generation: current, items: input, task: task, continuation: continuation, gate: gate)
        continuation.onTermination = { termination in
            guard case .cancelled = termination else { return }
            Task { await self.cancelReply(generation: current) }
        }
        return AsyncThrowingStream { try await gate.next() }
    }

    /// Stops the reply in flight (barge-in, takeover). Its input stays queued.
    public func cancelReply() {
        pending = abandonReply() + pending
    }

    /// Forgets the chain and everything queued; ends any reply in flight.
    public func reset() {
        _ = abandonReply()
        _ = abandonStaging()
        pending = []
        headID = nil
        generation += 1
    }

    /// Waits until no stage is in flight (for tests).
    func settle() async {
        while let task = staging?.task {
            await task.value
        }
    }

    // MARK: Replies

    private func runReply(generation current: Int, input: [GatewayInputItem]) async {
        var previous = headID
        while true {
            let request = GatewayRequest(input: input, instructions: instructions, previousResponseID: previous, tools: tools)
            var emittedOutput = false
            do {
                for try await event in responder.stream(request) {
                    guard let reply, reply.generation == current else { return }
                    switch event {
                    case .created: break
                    case .textDelta(let text):
                        if !text.isEmpty { emittedOutput = true }
                    case .functionCall:
                        emittedOutput = true
                    case .completed(let completion):
                        headID = completion.responseID
                        self.reply = nil
                        reply.continuation.yield(event)
                        reply.continuation.finish()
                        startStagingIfIdle()
                        return
                    }
                    reply.continuation.yield(event)
                }
                // The responder ends without completion only when this task was cancelled.
                guard reply?.generation == current else { return }
                fail(generation: current, GatewayError.streamEndedEarly)
                return
            } catch GatewayError.previousResponseNotFound {
                guard reply?.generation == current else { return }
                headID = nil
                // A reader may already have executed a command or buffered a partial line.
                guard previous != nil, !emittedOutput else {
                    fail(generation: current, GatewayError.previousResponseNotFound, requeue: !emittedOutput)
                    return
                }
                previous = nil
            } catch {
                guard reply?.generation == current else { return }
                fail(generation: current, error)
                return
            }
        }
    }

    private func fail(generation current: Int, _ error: Error, requeue: Bool = true) {
        guard let reply, reply.generation == current else { return }
        self.reply = nil
        if requeue {
            pending = reply.items + pending
            trimPending()
        }
        reply.continuation.finish(throwing: error)
    }

    private func cancelReply(generation current: Int) {
        guard reply?.generation == current else { return }
        cancelReply()
    }

    /// Ends the reply in flight and returns its input.
    private func abandonReply() -> [GatewayInputItem] {
        guard let reply else { return [] }
        self.reply = nil
        reply.gate.close()
        reply.task.cancel()
        reply.continuation.finish()
        return reply.items
    }

    // MARK: Staging

    private func startStagingIfIdle() {
        guard staging == nil, reply == nil, !pending.isEmpty else { return }
        let items = pending
        pending = []
        generation += 1
        let current = generation
        let request = GatewayRequest(input: items, instructions: instructions, previousResponseID: headID, generate: false, tools: tools)
        let task = Task { await self.runStage(generation: current, request: request) }
        staging = Staging(generation: current, items: items, task: task)
    }

    private func runStage(generation current: Int, request: GatewayRequest) async {
        do {
            let id = try await responder.stage(request)
            guard let staging, staging.generation == current else { return }
            self.staging = nil
            headID = id
            startStagingIfIdle()
        } catch {
            guard let staging, staging.generation == current else { return }
            self.staging = nil
            pending = staging.items + pending
            trimPending()
            if case GatewayError.previousResponseNotFound = error {
                headID = nil
                startStagingIfIdle()
            }
            // Other failures wait for the next stage or reply, which carries these items along.
        }
    }

    /// Ends the stage in flight and returns its input.
    private func abandonStaging() -> [GatewayInputItem] {
        guard let staging else { return [] }
        self.staging = nil
        staging.task.cancel()
        return staging.items
    }

    private func trimPending() {
        var excess = pending.count - Self.maxQueuedItems
        guard excess > 0 else { return }
        pending.removeAll { item in
            guard excess > 0, item.isDroppable else { return false }
            excess -= 1
            return true
        }
    }
}

private extension GatewayInputItem {
    /// Frames and text headers can be dropped when the queue overflows; the user's voice cannot.
    var isDroppable: Bool {
        guard case .user(let content) = self else { return false }
        return !content.contains { if case .wav = $0 { return true } else { return false } }
    }
}

/// Hands a reply's events to its one reader until the reply is abandoned. Closing it drops events
/// already buffered but not yet read: after a barge-in, a command line that was in flight must
/// never reach the hands.
private final class ReplyGate: @unchecked Sendable {
    private let lock = NSLock()
    private var isOpen = true
    // Only the stream's single reader touches the iterator.
    private var iterator: AsyncThrowingStream<GatewayEvent, Error>.AsyncIterator

    init(_ events: AsyncThrowingStream<GatewayEvent, Error>) {
        iterator = events.makeAsyncIterator()
    }

    func close() {
        lock.withLock { isOpen = false }
    }

    func next() async throws -> GatewayEvent? {
        guard lock.withLock({ isOpen }) else { return nil }
        let event = try await iterator.next()
        return lock.withLock { isOpen } ? event : nil
    }
}
