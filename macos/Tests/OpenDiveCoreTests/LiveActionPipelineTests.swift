import Foundation
import os
import Testing
@testable import OpenDiveCore

@Suite(.timeLimit(.minutes(1)))
@MainActor
struct LiveActionPipelineTests {
    @MainActor
    private final class Input: LiveActionExecuting {
        var commands: [LiveComputerCommand] = []
        var releases = 0
        var execute: @MainActor (LiveComputerCommand) async -> LiveInputResult = { _ in .done("performed") }

        func perform(_ command: LiveComputerCommand) async -> LiveInputResult {
            commands.append(command)
            return await execute(command)
        }

        func cancel() { releases += 1 }
    }

    private struct Pause: Sendable {
        let reached = AsyncStream<CheckedContinuation<Void, Never>>.makeStream()

        func wait() async {
            await withCheckedContinuation { continuation in
                reached.continuation.yield(continuation)
            }
        }
    }

    private let input = Input()
    private let pipeline: LiveActionPipeline
    private let results = AsyncStream<LiveCommandResult>.makeStream()

    init() {
        pipeline = LiveActionPipeline(executor: input, confirmationMode: .ask)
        pipeline.onResult = { [results] result in results.continuation.yield(result) }
        pipeline.onEndRequested = { Issue.record("Unexpected session end") }
        pipeline.start()
    }

    private func next<T: Sendable>(_ stream: AsyncStream<T>) async throws -> T {
        var iterator = stream.makeAsyncIterator()
        let value = await iterator.next()
        return try #require(value)
    }

    private func enqueue(_ id: String, text: String = "x\n") {
        pipeline.enqueue(LiveCommand(type: "computer.text", fields: ["text": .string(text)]), id: id, capturedAt: nil)
    }

    @Test(arguments: [true, false])
    func withdrawalStopsBeforeReturnAndLiftsOnlyHeldKeys(keyDown: Bool) async throws {
        defer { pipeline.stop() }
        let pause = Pause()
        let events = OSAllocatedUnfairLock(initialState: [String]())
        input.execute = { command in
            guard case let .text(text) = command else { return .blocked(.unknownKey("")) }
            let held = HeldInput<String>(interrupted: { false }) { key in events.withLock { $0.append(key) } }
            do {
                try await held.run { input in
                    for chunk in TypingPlan.chunks(text) {
                        let key = switch chunk {
                        case .text(let run): run
                        case .key(let name): name
                        }
                        try input.press("\(key) down", release: "\(key) up")
                        if key == "x" && keyDown { await pause.wait() }
                        try input.lift()
                        if key == "x" && !keyDown { await pause.wait() }
                    }
                }
                return .done("typed")
            } catch {
                #expect(Task.isCancelled)
                return .interrupted
            }
        }
        enqueue("a")
        let resume = try await next(pause.reached.stream)
        #expect(events.withLock { $0 } == (keyDown ? ["x down"] : ["x down", "x up"]))
        pipeline.serviceCancelled("a")
        #expect(input.releases == 1)
        #expect(events.withLock { $0 } == ["x down", "x up"])
        resume.resume()
        let result = try await next(results.stream)
        #expect(result == LiveCommandResult(commandID: "a", status: .interrupted, code: "cancelled"))
        var notice = LiveInterruptionNotice()
        notice.observe(result)
        #expect(notice.userReleasedControl() == nil)
        enqueue("a", text: "y")
        let following = try await next(results.stream)
        #expect(following == LiveCommandResult(commandID: "a", status: .succeeded, code: nil))
        #expect(events.withLock { $0 } == ["x down", "x up", "y down", "y up"])
    }

    @Test func withdrawingAQueuedCommandLeavesTheRunningTaskAlone() async throws {
        defer { pipeline.stop() }
        let pause = Pause()
        input.execute = { _ in
            await pause.wait()
            #expect(!Task.isCancelled)
            return .done("typed")
        }
        enqueue("a")
        let resume = try await next(pause.reached.stream)
        enqueue("b")
        pipeline.serviceCancelled("b")
        #expect(input.releases == 0)
        resume.resume()
        let running = try await next(results.stream)
        let queued = try await next(results.stream)
        #expect(running == LiveCommandResult(commandID: "a", status: .succeeded, code: nil))
        #expect(queued == LiveCommandResult(commandID: "b", status: .skipped, code: "cancelled"))
        #expect(input.commands == [.text("x\n")])
    }

    @Test(arguments: [LiveInputResult.done("typed"), .blocked(.sensitiveControl)])
    func withdrawalCannotRewriteSuccessOrRefusal(completed: LiveInputResult) async throws {
        defer { pipeline.stop() }
        let pause = Pause()
        input.execute = { _ in
            await pause.wait()
            #expect(Task.isCancelled)
            return completed
        }
        enqueue("a")
        let resume = try await next(pause.reached.stream)
        pipeline.serviceCancelled("a")
        resume.resume()
        let result = try await next(results.stream)
        #expect(result == LiveCommandResult(commandID: "a", result: completed))
    }

    @Test func takeoverStillInterruptsAndBlocksQueuedInput() async throws {
        defer { pipeline.stop() }
        let pause = Pause()
        input.execute = { _ in
            await pause.wait()
            return .interrupted
        }
        enqueue("a")
        let resume = try await next(pause.reached.stream)
        enqueue("b")
        pipeline.userTookControl()
        resume.resume()
        let running = try await next(results.stream)
        let queued = try await next(results.stream)
        #expect(running == LiveCommandResult(commandID: "a", status: .interrupted, code: "user_input"))
        #expect(queued == LiveCommandResult(commandID: "b", status: .skipped, code: "user_input"))
        #expect(input.releases == 1)
    }

    @Test func oldCompletionCannotAnswerOrDisarmAReusedIDAfterReset() async throws {
        defer { pipeline.stop() }
        let pause = Pause()
        input.execute = { command in
            await pause.wait()
            #expect(Task.isCancelled)
            return command == .text("old") ? .done("typed") : .interrupted
        }
        let oldConsumer = try #require(pipeline.consumer)
        enqueue("a", text: "old")
        let old = try await next(pause.reached.stream)
        enqueue("discarded")
        pipeline.connectionReset()
        enqueue("a", text: "new")
        let new = try await next(pause.reached.stream)
        old.resume()
        await oldConsumer.value
        pipeline.serviceCancelled("a")
        new.resume()
        let result = try await next(results.stream)
        #expect(result == LiveCommandResult(commandID: "a", status: .interrupted, code: "cancelled"))
        #expect(input.commands == [.text("old"), .text("new")])
        #expect(input.releases == 2)
    }
}
