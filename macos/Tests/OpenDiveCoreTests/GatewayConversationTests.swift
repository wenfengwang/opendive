import Foundation
import Testing
@testable import OpenDiveCore

/// A scripted gateway: replies stream on demand, stages finish when the test says so.
final class FakeGateway: GatewayResponding, @unchecked Sendable {
    enum Kind: Equatable { case reply, stage }

    private let lock = NSLock()
    private var log: [(Kind, GatewayRequest)] = []
    private var replies: [AsyncThrowingStream<GatewayEvent, Error>.Continuation] = []
    private var stages: [CheckedContinuation<String, Error>] = []
    private var stageWaiters: [CheckedContinuation<Void, Never>] = []
    private var replyWaiters: [CheckedContinuation<Void, Never>] = []

    var requests: [(Kind, GatewayRequest)] { lock.withLock { log } }

    func stream(_ request: GatewayRequest) -> AsyncThrowingStream<GatewayEvent, Error> {
        let (stream, continuation) = AsyncThrowingStream.makeStream(of: GatewayEvent.self)
        let waiters = lock.withLock { () -> [CheckedContinuation<Void, Never>] in
            log.append((.reply, request))
            replies.append(continuation)
            defer { replyWaiters.removeAll() }
            return replyWaiters
        }
        waiters.forEach { $0.resume() }
        return stream
    }

    func stage(_ request: GatewayRequest) async throws -> String {
        try await withTaskCancellationHandler {
            try await withCheckedThrowingContinuation { (continuation: CheckedContinuation<String, Error>) in
                let waiters = lock.withLock { () -> [CheckedContinuation<Void, Never>] in
                    log.append((.stage, request))
                    stages.append(continuation)
                    defer { stageWaiters.removeAll() }
                    return stageWaiters
                }
                waiters.forEach { $0.resume() }
            }
        } onCancel: {
            self.failStage(CancellationError())
        }
    }

    /// Waits until at least `count` requests of `kind` have arrived.
    func waitFor(_ kind: Kind, count: Int) async {
        while true {
            let ready = lock.withLock { log.filter { $0.0 == kind }.count >= count }
            if ready { return }
            await withCheckedContinuation { (waiter: CheckedContinuation<Void, Never>) in
                let resumeNow = lock.withLock { () -> Bool in
                    if log.filter({ $0.0 == kind }).count >= count { return true }
                    if kind == .stage { stageWaiters.append(waiter) } else { replyWaiters.append(waiter) }
                    return false
                }
                if resumeNow { waiter.resume() }
            }
        }
    }

    func finishStage(id: String) {
        lock.withLock { stages.isEmpty ? nil : stages.removeFirst() }?.resume(returning: id)
    }

    func failStage(_ error: Error) {
        lock.withLock { stages.isEmpty ? nil : stages.removeFirst() }?.resume(throwing: error)
    }

    /// Plays events into the `index`th reply stream, once the conversation has opened it.
    func reply(_ index: Int, _ events: [GatewayEvent], finish: Bool = true, error: Error? = nil) async {
        await waitFor(.reply, count: index + 1)
        let continuation = lock.withLock { replies[index] }
        events.forEach { continuation.yield($0) }
        if let error {
            continuation.finish(throwing: error)
        } else if finish {
            continuation.finish()
        }
    }
}

@Suite("Gateway conversation")
struct GatewayConversationTests {
    let frame1: GatewayInputItem = .user([.text("Frame time: 1")])
    let frame2: GatewayInputItem = .user([.text("Frame time: 2")])
    let speech: GatewayInputItem = .user([.wav(Data([1, 2, 3]))])

    private func completed(_ id: String) -> GatewayEvent {
        .completed(GatewayCompletion(responseID: id, status: "completed", usage: nil, serviceTier: nil))
    }

    private func collect(_ stream: AsyncThrowingStream<GatewayEvent, Error>) async throws -> [GatewayEvent] {
        var events: [GatewayEvent] = []
        for try await event in stream { events.append(event) }
        return events
    }

    @Test func chainsRepliesAndSendsInstructionsEveryTime() async throws {
        let gateway = FakeGateway()
        let conversation = GatewayConversation(responder: gateway, instructions: "persona")
        let first = await conversation.respond([frame1])
        await gateway.reply(0, [.created(responseID: "r1"), .textDelta("Hi"), completed("r1")])
        #expect(try await collect(first).count == 3)
        #expect(await conversation.headID == "r1")

        let second = await conversation.respond([frame2])
        await gateway.reply(1, [.created(responseID: "r2"), completed("r2")])
        _ = try await collect(second)

        let requests = gateway.requests.map(\.1)
        #expect(requests[0].previousResponseID == nil)
        #expect(requests[1].previousResponseID == "r1")
        #expect(requests.allSatisfy { $0.instructions == "persona" && $0.generate })
        #expect(await conversation.headID == "r2")
    }

    @Test func stagesWhileIdleAndChainsTheReplyOnTheStage() async throws {
        let gateway = FakeGateway()
        let conversation = GatewayConversation(responder: gateway, instructions: "persona")
        await conversation.stage([frame1])
        await gateway.waitFor(.stage, count: 1)
        gateway.finishStage(id: "s1")
        await conversation.settle()
        #expect(await conversation.headID == "s1")
        #expect(await conversation.unsentItemCount == 0)

        let reply = await conversation.respond([speech])
        await gateway.reply(0, [.created(responseID: "r1"), completed("r1")])
        _ = try await collect(reply)

        let requests = gateway.requests
        #expect(requests[0].0 == .stage)
        #expect(requests[0].1.input == [frame1])
        #expect(requests[0].1.instructions == "persona", "same prefix as the reply, so the gateway cache is reused")
        #expect(requests[1].0 == .reply)
        #expect(requests[1].1.previousResponseID == "s1")
        #expect(requests[1].1.input == [speech])
    }

    @Test func stagesOneRequestAtATimeAndBatchesTheRest() async throws {
        let gateway = FakeGateway()
        let conversation = GatewayConversation(responder: gateway, instructions: "p")
        await conversation.stage([frame1])
        await gateway.waitFor(.stage, count: 1)
        await conversation.stage([frame2])
        await conversation.stage([speech])
        #expect(gateway.requests.count == 1)
        gateway.finishStage(id: "s1")
        await gateway.waitFor(.stage, count: 2)
        let second = gateway.requests[1].1
        #expect(second.previousResponseID == "s1")
        #expect(second.input == [frame2, speech])
        gateway.finishStage(id: "s2")
        await conversation.settle()
        #expect(await conversation.headID == "s2")
    }

    @Test func aReplyDoesNotWaitForAStageInFlight() async throws {
        let gateway = FakeGateway()
        let conversation = GatewayConversation(responder: gateway, instructions: "p")
        await conversation.stage([frame1])
        await gateway.waitFor(.stage, count: 1)

        let reply = await conversation.respond([speech])
        await gateway.waitFor(.reply, count: 1)
        let request = gateway.requests[1].1
        #expect(request.previousResponseID == nil, "the unfinished stage cannot be chained on")
        #expect(request.input == [frame1, speech], "its items travel inline instead")

        gateway.finishStage(id: "late-stage")   // arrives after it was abandoned
        await gateway.reply(0, [.created(responseID: "r1"), completed("r1")])
        _ = try await collect(reply)
        await conversation.settle()
        #expect(await conversation.headID == "r1")
    }

    @Test func queuesInputWhileAReplyIsGeneratingAndStagesItAfterwards() async throws {
        let gateway = FakeGateway()
        let conversation = GatewayConversation(responder: gateway, instructions: "p")
        let reply = await conversation.respond([speech])
        await conversation.stage([frame2])
        #expect(gateway.requests.count == 1, "nothing is sent on its own while a step is generating")
        #expect(await conversation.unsentItemCount == 2)

        await gateway.reply(0, [.created(responseID: "r1"), completed("r1")])
        _ = try await collect(reply)
        await gateway.waitFor(.stage, count: 1)
        let stage = gateway.requests[1].1
        #expect(stage.previousResponseID == "r1")
        #expect(stage.input == [frame2])
    }

    @Test func aCancelledReplyKeepsItsInputForTheNextStep() async throws {
        let gateway = FakeGateway()
        let conversation = GatewayConversation(responder: gateway, instructions: "p")
        let first = await conversation.respond([speech])
        await gateway.reply(0, [.created(responseID: "r-cancelled"), .textDelta("Sure, open")], finish: false)
        var iterator = first.makeAsyncIterator()
        #expect(try await iterator.next() == .created(responseID: "r-cancelled"))
        #expect(try await iterator.next() == .textDelta("Sure, open"))

        // Barge-in: the user speaks again before the reply completed.
        let second = await conversation.respond([frame2])
        await gateway.reply(0, [.textDelta(" late text"), completed("r-cancelled")])  // late events are ignored
        #expect(try await iterator.next() == nil, "the superseded stream ends")

        await gateway.waitFor(.reply, count: 2)
        let request = gateway.requests[1].1
        #expect(request.previousResponseID == nil)
        #expect(request.input == [speech, frame2])
        await gateway.reply(1, [.created(responseID: "r2"), completed("r2")])
        _ = try await collect(second)
        #expect(await conversation.headID == "r2")
    }

    @Test func cancelReplyStopsTheStreamAndRequeuesInput() async throws {
        let gateway = FakeGateway()
        let conversation = GatewayConversation(responder: gateway, instructions: "p")
        let reply = await conversation.respond([speech])
        await conversation.cancelReply()
        #expect(try await collect(reply).isEmpty)
        #expect(await conversation.unsentItemCount == 1)
    }

    @Test func eventsBufferedBeforeACancelAreNeverDelivered() async throws {
        let gateway = FakeGateway()
        let conversation = GatewayConversation(responder: gateway, instructions: "p")
        let reply = await conversation.respond([speech])
        var iterator = reply.makeAsyncIterator()
        await gateway.reply(0, [.created(responseID: "r1"), .textDelta("click 10 10\n"), .textDelta("type \"x\"\n")], finish: false)
        #expect(try await iterator.next() == .created(responseID: "r1"))
        // Let the conversation forward the remaining deltas into the reply's buffer, unread.
        for _ in 0..<50 { await Task.yield() }
        await conversation.cancelReply()
        #expect(try await iterator.next() == nil, "a command read after barge-in would act on a stale screen")
    }

    @Test func cancellingTheReadingTaskCancelsTheReply() async throws {
        let gateway = FakeGateway()
        let conversation = GatewayConversation(responder: gateway, instructions: "p")
        let reply = await conversation.respond([speech])
        let reader = Task { try await collect(reply) }
        await gateway.reply(0, [.created(responseID: "r1")], finish: false)
        reader.cancel()
        _ = try? await reader.value
        while await conversation.isReplying { await Task.yield() }
        #expect(await conversation.unsentItemCount == 1, "its input waits for the next step")
    }

    @Test func aFailedReplyThrowsAndKeepsItsInput() async throws {
        let gateway = FakeGateway()
        let conversation = GatewayConversation(responder: gateway, instructions: "p")
        let reply = await conversation.respond([speech])
        await gateway.reply(0, [], error: GatewayError.unreachable("refused"))
        await #expect(throws: GatewayError.unreachable("refused")) { _ = try await collect(reply) }
        #expect(await conversation.unsentItemCount == 1)

        let retry = await conversation.respond([frame2])
        await gateway.waitFor(.reply, count: 2)
        #expect(gateway.requests[1].1.input == [speech, frame2])
        await gateway.reply(1, [.created(responseID: "r1"), completed("r1")])
        _ = try await collect(retry)
    }

    @Test(arguments: [false, true])
    func startsAFreshChainWhenTheGatewayForgotTheOldOne(afterMetadata: Bool) async throws {
        let gateway = FakeGateway()
        let conversation = GatewayConversation(responder: gateway, instructions: "p")
        let first = await conversation.respond([frame1])
        await gateway.reply(0, [.created(responseID: "r1"), completed("r1")])
        _ = try await collect(first)

        let second = await conversation.respond([speech])
        let metadata: [GatewayEvent] = afterMetadata ? [.created(responseID: "lost"), .textDelta("")] : []
        await gateway.reply(1, metadata, error: GatewayError.previousResponseNotFound)
        await gateway.waitFor(.reply, count: 3)
        let retry = gateway.requests[2].1
        #expect(retry.previousResponseID == nil)
        #expect(retry.input == [speech])
        await gateway.reply(2, [.created(responseID: "r2"), completed("r2")])
        #expect(try await collect(second).last == completed("r2"))
        #expect(await conversation.headID == "r2")
    }

    @Test(arguments: [
        GatewayEvent.textDelta("cli"),
        .textDelta("click 10 20\n"),
        .functionCall(GatewayFunctionCall(callID: "c1", name: "click", arguments: "{}")),
    ])
    func lateMissingResponseNeverRetriesOrRequeuesExposedInput(_ output: GatewayEvent) async throws {
        let gateway = FakeGateway()
        let conversation = GatewayConversation(responder: gateway, instructions: "p")
        let first = await conversation.respond([frame1])
        await gateway.reply(0, [completed("r1")])
        _ = try await collect(first)

        let second = await conversation.respond([speech])
        await conversation.enqueue([frame2])
        await gateway.reply(1, [output, .textDelta("")], error: GatewayError.previousResponseNotFound)
        while await conversation.isReplying && gateway.requests.count == 2 { await Task.yield() }
        if gateway.requests.count > 2 {
            // Finish a buggy retry so the regression reports a failure instead of hanging.
            await gateway.reply(2, [], error: GatewayError.previousResponseNotFound)
        }
        await #expect(throws: GatewayError.previousResponseNotFound) { _ = try await collect(second) }
        #expect(gateway.requests.count == 2)
        #expect(await conversation.headID == nil)
        #expect(await conversation.unsentItemCount == 1)
        let next = gateway.requests.count
        let third = await conversation.respond([])
        await gateway.reply(next, [completed("r3")])
        _ = try await collect(third)
        #expect(gateway.requests[next].1.previousResponseID == nil)
        #expect(gateway.requests[next].1.input == [frame2])
    }

    @Test func aFailedStageKeepsItsItemsForTheReply() async throws {
        let gateway = FakeGateway()
        let conversation = GatewayConversation(responder: gateway, instructions: "p")
        await conversation.stage([frame1])
        await gateway.waitFor(.stage, count: 1)
        gateway.failStage(GatewayError.timedOut)
        await conversation.settle()
        #expect(await conversation.unsentItemCount == 1)
        #expect(await conversation.headID == nil)

        let reply = await conversation.respond([speech])
        await gateway.waitFor(.reply, count: 1)
        #expect(gateway.requests[1].1.input == [frame1, speech])
        await gateway.reply(0, [.created(responseID: "r1"), completed("r1")])
        _ = try await collect(reply)
    }

    @Test func enqueuedInputWaitsForTheNextRequest() async throws {
        let gateway = FakeGateway()
        let conversation = GatewayConversation(responder: gateway, instructions: "p")
        await conversation.enqueue([frame1])
        #expect(gateway.requests.isEmpty)
        #expect(await conversation.unsentItemCount == 1)
        let reply = await conversation.respond([speech])
        await gateway.reply(0, [.created(responseID: "r1"), completed("r1")])
        _ = try await collect(reply)
        #expect(gateway.requests.map(\.1.input) == [[frame1, speech]])
    }

    @Test func dropsOldFramesButNeverSpeechWhenTheQueueOverflows() async throws {
        let gateway = FakeGateway()
        let conversation = GatewayConversation(responder: gateway, instructions: "p")
        let reply = await conversation.respond([frame1])   // keeps everything else queued
        await conversation.stage([speech])
        for index in 0..<40 {
            await conversation.stage([.user([.text("Frame time: \(index)")])])
        }
        #expect(await conversation.unsentItemCount == GatewayConversation.maxQueuedItems + 1)
        await conversation.cancelReply()
        _ = try await collect(reply)

        let next = await conversation.respond([])
        await gateway.waitFor(.reply, count: 2)
        let input = gateway.requests[1].1.input
        #expect(input.contains(speech))
        #expect(input.last == .user([.text("Frame time: 39")]), "the newest frames are kept")
        await conversation.cancelReply()
        _ = try await collect(next)
    }

    @Test func resetForgetsEverythingAndEndsTheReply() async throws {
        let gateway = FakeGateway()
        let conversation = GatewayConversation(responder: gateway, instructions: "p")
        let first = await conversation.respond([frame1])
        await gateway.reply(0, [.created(responseID: "r1"), completed("r1")])
        _ = try await collect(first)
        let reply = await conversation.respond([speech])
        await conversation.reset()
        #expect(try await collect(reply).isEmpty)
        #expect(await conversation.headID == nil)
        #expect(await conversation.unsentItemCount == 0)
    }
}
