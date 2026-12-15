import Foundation
import Testing
@testable import OpenDiveCore

/// Holds every request until the test releases it, even after cancellation.
private final class ControlledModel: DraftModel {
    struct Call: Sendable {
        let request: DraftRequest
        let emit: @Sendable (String) async -> Void
        let completion: CheckedContinuation<Void, Error>
    }

    private let calls = AsyncStream.makeStream(of: Call.self)

    func generate(
        _ request: DraftRequest,
        emit: @escaping @Sendable (String) async -> Void
    ) async throws {
        try await withCheckedThrowingContinuation { completion in
            calls.continuation.yield(Call(request: request, emit: emit, completion: completion))
        }
    }

    func next() async throws -> Call {
        var iterator = calls.stream.makeAsyncIterator()
        return try #require(await iterator.next())
    }
}

private enum ModelFailure: Error { case unavailable }

@Suite(.timeLimit(.minutes(1)))
struct DraftHarnessTests {
    private let model = ControlledModel()

    @Test func streamsPartialDraftAndEndsSession() async throws {
        let harness = DraftHarness(model: model)
        var changes = await harness.updates().makeAsyncIterator()
        #expect(await changes.next() == DraftSnapshot())
        await harness.start("  ")
        #expect(await harness.snapshot.phase == .ready)
        await harness.start("Write")
        let call = try await model.next()
        #expect(call.request == DraftRequest(instruction: "Write", draft: ""))
        #expect(await changes.next()?.phase == .running)
        await harness.start("Second task")
        await call.emit("Hello")
        #expect(await changes.next()?.draft == "Hello")
        await call.emit(" world")
        #expect(await changes.next()?.draft == "Hello world")
        call.completion.resume()
        #expect(await changes.next()?.phase == .completed)
        await call.emit("late")
        #expect(await harness.snapshot.draft == "Hello world")
        await harness.endSession()
        #expect(await changes.next()?.phase == .ended)
        #expect(await changes.next() == nil)
        #expect(await harness.snapshot.draft.isEmpty)
        #expect(await harness.snapshot.instruction.isEmpty)
    }

    @Test func correctionReplacesOnlyTheAgentDraftAndRejectsLateFailures() async throws {
        let harness = DraftHarness(model: model)
        await harness.start("Write two paragraphs")
        let first = try await model.next()
        let oldTask = try #require(await harness.activeTask)
        await first.emit("First line")
        await harness.correct("改成一句")
        let replacement = try await model.next()
        #expect(replacement.request == DraftRequest(instruction: "改成一句", draft: "First line"))
        #expect(oldTask.isCancelled)
        #expect(await harness.snapshot.draft == "First line")
        await replacement.emit("一句")
        await first.emit("obsolete")
        first.completion.resume(throwing: ModelFailure.unavailable)
        await oldTask.value
        #expect(await harness.snapshot.phase == .running)
        #expect(await harness.snapshot.draft == "一句")
        await replacement.emit("中文。")
        let task = try #require(await harness.activeTask)
        replacement.completion.resume()
        await task.value
        #expect(await harness.snapshot.phase == .completed)
        #expect(await harness.snapshot.draft == "一句中文。")
    }

    @Test func obsoleteSuccessCannotChangeANewerCompletedResult() async throws {
        let harness = DraftHarness(model: model)
        await harness.start("Old")
        let old = try await model.next()
        let oldTask = try #require(await harness.activeTask)
        await harness.correct("Current")
        let current = try await model.next()
        let newTask = try #require(await harness.activeTask)
        await current.emit("Current result")
        current.completion.resume()
        await newTask.value
        let result = await harness.snapshot
        #expect(result.phase == .completed)
        #expect(result.draft == "Current result")
        await old.emit("Obsolete final chunk")
        old.completion.resume()
        await oldTask.value
        #expect(await harness.snapshot == result)

        await harness.correct("Follow up")
        let followUp = try await model.next()
        #expect(followUp.request.draft == result.draft)
        followUp.completion.resume()
    }

    @Test func pauseRequiresExplicitResumeEvenAfterACorrection() async throws {
        let harness = DraftHarness(model: model)
        await harness.start("Write")
        let first = try await model.next()
        let oldTask = try #require(await harness.activeTask)
        await harness.pause()
        await first.emit("do not write")
        await harness.correct("Shorten")
        await harness.takeOver()
        await harness.releaseControl()
        #expect(await harness.snapshot.phase == .paused)
        #expect(await harness.snapshot.draft.isEmpty)
        await harness.resume()
        let resumed = try await model.next()
        #expect(resumed.request.instruction == "Shorten")
        first.completion.resume()
        await oldTask.value
        #expect(await harness.snapshot.phase == .running)
        await resumed.emit("Short")
        resumed.completion.resume()
        #expect(await harness.snapshot.draft == "Short")
    }

    @Test func takeoverRechecksOwnershipAndPreservesHumanEdits() async throws {
        let harness = DraftHarness(model: model)
        await harness.start("Write")
        let first = try await model.next()
        await first.emit("Draft")
        await harness.takeOver()
        await first.emit("late")
        first.completion.resume()
        #expect(await harness.snapshot.phase == .takenOver)
        await harness.correct("Revise")
        #expect(await harness.snapshot.phase == .takenOver)
        await harness.releaseControl()
        let second = try await model.next()
        #expect(second.request == DraftRequest(instruction: "Revise", draft: "Draft"))
        await harness.takeOver()
        await harness.manualEdit("My own sentence")
        await harness.releaseControl()
        await harness.correct("Rewrite")
        await harness.resume()
        await second.emit("obsolete")
        second.completion.resume()
        #expect(await harness.snapshot.phase == .needsInput)
        #expect(await harness.snapshot.draft == "My own sentence")
        await harness.stop()
        #expect(await harness.snapshot.phase == .stopped)
        #expect(await harness.snapshot.draft == "My own sentence")
    }

    @Test func targetSwitchBlocksWritesAndRequiresRevalidation() async throws {
        let harness = DraftHarness(model: model)
        await harness.start("Write")
        let first = try await model.next()
        await first.emit("Original")
        await harness.observeTarget(UUID())
        await harness.resume()
        #expect(await harness.snapshot.phase == .paused)
        await harness.observeTarget(harness.targetID)
        #expect(await harness.snapshot.phase == .paused)
        await harness.resume()
        let second = try await model.next()
        await first.emit("wrong destination")
        first.completion.resume()
        #expect(second.request.draft == "Original")
        await second.emit("Safe")
        second.completion.resume()
        #expect(await harness.snapshot.draft == "Safe")
    }

    @Test func stopDoesNotWaitForModelOrAllowARestart() async throws {
        let harness = DraftHarness(model: model)
        await harness.start("Write")
        let call = try await model.next()
        let task = try #require(await harness.activeTask)
        await call.emit("Partial")
        await harness.stop()
        #expect(await harness.snapshot.phase == .stopped)
        #expect(task.isCancelled)
        await harness.resume()
        await harness.releaseControl()
        await harness.start("Try again")
        await harness.correct("Try again")
        await call.emit("late")
        call.completion.resume()
        await task.value
        #expect(await harness.snapshot.phase == .stopped)
        #expect(await harness.snapshot.draft == "Partial")
    }

    @Test func endSessionWhileRunningDiscardsLateInput() async throws {
        let harness = DraftHarness(model: model)
        await harness.start("Write")
        let first = try await model.next()
        let task = try #require(await harness.activeTask)
        await first.emit("Temporary")
        await harness.endSession()
        await first.emit("obsolete")
        first.completion.resume()
        await task.value
        await harness.start("again")
        var changes = await harness.updates().makeAsyncIterator()
        #expect(await changes.next()?.phase == .ended)
        #expect(await changes.next() == nil)
        #expect(await harness.snapshot.draft.isEmpty)
        #expect(await harness.snapshot.instruction.isEmpty)
    }

    @Test(arguments: [false, true])
    func emptyOrFailedGenerationNeverReportsSuccess(partial: Bool) async throws {
        let harness = DraftHarness(model: model)
        await harness.start("Write")
        let call = try await model.next()
        let task = try #require(await harness.activeTask)
        if partial {
            await call.emit("Partial")
            call.completion.resume(throwing: ModelFailure.unavailable)
        } else {
            call.completion.resume()
        }
        await task.value
        #expect(await harness.snapshot.phase == .failed)
        #expect(await harness.snapshot.draft == (partial ? "Partial" : ""))
    }
}
