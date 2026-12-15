import Foundation
import OpenDiveCore
import Testing
@testable import OpenDiveDemo

private struct WaitingWriter: DraftModel {
    func generate(
        _ request: DraftRequest,
        emit: @escaping @Sendable (String) async -> Void
    ) async throws {
        let gate = AsyncStream.makeStream(of: Void.self)
        defer { gate.continuation.finish() }
        await emit("First line")
        for await _ in gate.stream {}
    }
}

@Suite(.timeLimit(.minutes(1)))
struct DemoTests {
    @Test func scriptedPromptsProduceDistinctDrafts() async throws {
        let harness = DraftHarness(model: ScriptedWriter(delay: .zero))
        let updates = await harness.updates()
        await harness.start(Prompt.introduction.rawValue)
        for await state in updates {
            guard state.phase == .completed else { continue }
            if state.instruction == Prompt.introduction.rawValue {
                #expect(state.draft.components(separatedBy: "\n\n").count == 2)
                #expect(state.draft.contains("Mac"))
                await harness.correct(Prompt.correction.rawValue)
            } else {
                #expect(state.draft == "Open Skydive 让你用语音控制 Mac。")
                return
            }
        }
        Issue.record("The session ended before the correction completed.")
    }

    @Test func resumingRetainsTheExistingPrefix() async throws {
        let draft = "Open Skydive"
        let chunks = AsyncStream.makeStream(of: String.self)
        let request = DraftRequest(instruction: Prompt.introduction.rawValue, draft: draft)
        try await ScriptedWriter(delay: .zero).generate(request) { text in
            chunks.continuation.yield(text)
        }
        chunks.continuation.finish()
        var results = chunks.stream.makeAsyncIterator()
        let first = try #require(await results.next())
        #expect(first.hasPrefix(draft))
        #expect(first.count > draft.count)
    }

    @Test func takeoverAndStopKeepManualText() async {
        let harness = DraftHarness(model: WaitingWriter())
        await harness.start(Prompt.introduction.rawValue)
        await harness.takeOver()
        await harness.finishEditing("My edit", stopping: true)
        let result = await harness.snapshot
        #expect(result.phase == .stopped)
        #expect(result.draft == "My edit")
    }

    @Test @MainActor func stopBeforeEditorAppearsKeepsTheExistingDraft() async {
        let session = DemoSession(model: WaitingWriter())
        let harness = session.harness
        let states = await harness.updates()
        await harness.start(Prompt.introduction.rawValue)
        for await state in states where !state.draft.isEmpty { break }

        // The core accepted takeover, but this view hasn't displayed the editor.
        await harness.takeOver()
        #expect(await harness.snapshot.phase == .takenOver)
        #expect(session.editorText == nil)
        await harness.finishEditing(session.editorText, stopping: true)
        let stopped = await harness.snapshot
        #expect(stopped.phase == .stopped)
        #expect(stopped.draft == "First line")
    }

    @Test @MainActor func resetDetachesPendingWorkAndClearsTheView() async {
        let old = DemoSession(model: WaitingWriter())
        let observing = Task { await old.observe() }
        let states = await old.harness.updates()
        await old.harness.start(Prompt.introduction.rawValue)
        for await state in states where !state.draft.isEmpty { break }
        let fresh = await old.reset()
        await observing.value
        await old.harness.correct(Prompt.correction.rawValue)
        #expect(old.state.phase == .ended)
        #expect(old.state.draft.isEmpty)
        #expect(fresh.state == DraftSnapshot())
        #expect(await fresh.harness.snapshot == DraftSnapshot())
        #expect(old.harness.targetID != fresh.harness.targetID)
    }

    @Test func handBackRequiresUnchangedText() async {
        let harness = DraftHarness(model: WaitingWriter())
        await harness.start(Prompt.introduction.rawValue)
        await harness.takeOver()
        let takeover = await harness.snapshot
        await harness.finishEditing(takeover.draft, stopping: false)
        #expect(await harness.snapshot.phase == .running)
        await harness.takeOver()
        await harness.finishEditing("手动修改", stopping: false)
        let result = await harness.snapshot
        #expect(result.phase == .needsInput)
        #expect(result.draft == "手动修改")
        await harness.stop()
    }
}
