import Foundation
import OpenDiveCore
import Testing
@testable import OpenDiveWorkspace

/// Like the harness tests, allow an obsolete call to finish even after cancellation.
private final class ControlledModel: DraftModel {
    struct Call: Sendable {
        let request: DraftRequest
        let emit: @Sendable (String) async -> Void
        let completion: CheckedContinuation<Void, Error>
    }

    private let calls = AsyncStream.makeStream(of: Call.self)

    func generate(
        _ request: DraftRequest, emit: @escaping @Sendable (String) async -> Void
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

@Suite(.timeLimit(.minutes(1)))
@MainActor
struct WorkspaceTests {
    private let model = ControlledModel()
    private let workspace = Workspace()

    private func use(_ mode: WorkspaceMode) {
        let model = self.model
        workspace.configure(Writer(mode: mode) { _ in model })
    }

    @Test func titleKeepsTheFirstAcceptedInstructionAcrossCorrections() {
        let draft = workspace.selected
        let blank = draft.title
        use(.openAI)
        draft.composer = String(repeating: "a", count: 4097)
        draft.submit()
        #expect(draft.title == blank)
        workspace.useOffline()
        draft.composer = "  \n  Write: Notebook  \nCamera"
        draft.submit()
        let title = draft.title
        #expect(title == "1 · Notebook")
        for command in ["Bullets", "Shorten"] {
            draft.composer = command
            draft.submit()
            #expect(draft.title == title)
            #expect(draft.instruction == command)
        }
        workspace.endSession()
        #expect(!draft.title.contains("Notebook"))
        #expect(workspace.selected.title == blank)
    }

    @Test func titlesDistinguishDuplicateDraftsAndBoundLongNames() {
        let first = workspace.selected
        workspace.add()
        let second = workspace.selected
        #expect(first.title != second.title)
        for draft in [first, second] {
            draft.composer = "写：  上午逛博物馆\n下午看海"
            draft.submit()
            #expect(draft.title.hasSuffix("· 上午逛博物馆"))
        }
        #expect(first.title != second.title)
        workspace.add()
        workspace.selected.composer = "Plan: " + String(repeating: "图", count: 80)
        workspace.selected.submit()
        #expect(workspace.selected.title.contains("Plan: 图"))
        #expect(workspace.selected.title.count <= 44)
        workspace.endSession()
    }

    @Test func separateDraftsCompleteInReverseAndNeverStealSelection() async throws {
        use(.offline)
        let first = workspace.selected
        first.composer = "One"
        first.submit()
        let one = try await model.next()
        first.composer = "Unsent"
        workspace.add()
        let second = workspace.selected
        #expect(second.id != first.id)
        #expect(second.composer.isEmpty)
        second.composer = "Two"
        second.submit()
        let two = try await model.next()
        await two.emit("Beta")
        two.completion.resume()
        await second.work?.value
        await one.emit("Alpha")
        one.completion.resume()
        await first.work?.value
        #expect(first.text == "Alpha")
        #expect(second.text == "Beta")
        #expect(workspace.selected === second)
        workspace.select(first.id)
        workspace.select(UUID())
        #expect(workspace.selected === first)
        #expect(first.composer == "Unsent")
        #expect(first.instruction == "One")
        #expect(workspace.drafts.count == 2)
    }

    @Test func correctionAndStopRejectLateOutputAndDuplicateSends() async throws {
        use(.offline)
        let draft = workspace.selected
        draft.composer = "Write"
        draft.submit()
        draft.submit()
        let old = try await model.next()
        await old.emit("Old")
        let pending = draft.work
        draft.composer = "Rewrite"
        draft.submit()
        let new = try await model.next()
        #expect(new.request == DraftRequest(instruction: "Rewrite", draft: "Old"))
        await new.emit("New")
        await old.emit(" stale")
        old.completion.resume()
        await pending?.value
        #expect(draft.phase == .running)
        #expect(draft.text == "New")
        let task = draft.work
        draft.stop()
        #expect(task?.isCancelled == true)
        #expect(draft.phase == .stopped)
        await new.emit(" late")
        new.completion.resume()
        await task?.value
        draft.resume()
        draft.composer = "Again"
        draft.submit()
        #expect(!draft.canSubmit)
        #expect(draft.phase == .stopped)
        #expect(draft.text == "New")
    }

    @Test func pausedCorrectionWaitsAndUsesLatestInstructionOnly() async throws {
        use(.offline)
        let draft = workspace.selected
        draft.composer = "Original"
        draft.submit()
        let old = try await model.next()
        await old.emit("Opening")
        draft.pause()
        draft.composer = "Shorter"
        draft.submit()
        draft.composer = "一句"
        draft.submit()
        old.completion.resume()
        #expect(draft.phase == .paused)
        #expect(draft.work == nil)
        draft.resume()
        let current = try await model.next()
        #expect(current.request == DraftRequest(instruction: "一句", draft: "Opening"))
        await current.emit("一句。")
        current.completion.resume()
        await draft.work?.value
        #expect(draft.phase == .completed)
        #expect(draft.text == "一句。")
    }

    @Test func takeoverKeepsManualEditsAndUnchangedHandBackResumesExistingCall() async throws {
        use(.offline)
        let draft = workspace.selected
        draft.composer = "Write"
        draft.submit()
        let call = try await model.next()
        await call.emit("Partial")
        let first = draft.work
        draft.takeOver()
        draft.handBack()
        #expect(draft.phase == .running)
        #expect(first == draft.work)
        await call.emit(" draft")
        #expect(draft.text == "Partial draft")
        draft.takeOver()
        draft.edit("Mine")
        draft.handBack()
        await call.emit(" late")
        call.completion.resume()
        await first?.value
        #expect(draft.phase == .needsInput)
        #expect(!draft.canSubmit)
        #expect(draft.text == "Mine")
    }

    @Test func hostedReceivesOnlySubmittedTextAndNeverRepeatsOnResume() async throws {
        use(.offline)
        let draft = workspace.selected
        draft.composer = "Local"
        draft.submit()
        let first = try await model.next()
        await first.emit("Local draft")
        first.completion.resume()
        await draft.work?.value
        use(.openAI)
        draft.composer = "Sent"
        draft.submit()
        let call = try await model.next()
        #expect(call.request == DraftRequest(instruction: "Sent", draft: ""))
        let pending = draft.work
        draft.pause()
        let held = Task { await call.emit("Hosted") }
        while draft.waiter == nil { await Task.yield() }
        #expect(draft.text == "Local draft")
        draft.resume()
        await held.value
        #expect(pending == draft.work)
        #expect(draft.text == "Hosted")
        call.completion.resume()
        await pending?.value
        draft.takeOver()
        draft.edit("Private")
        draft.handBack()
        draft.composer = "Send"
        draft.submit()
        #expect(draft.phase == .needsInput)
        #expect(draft.work == nil)
    }

    @Test func revocationCancelsHostedCallsAndDoesNotAffectLocalWork() async throws {
        use(.offline)
        let local = workspace.selected
        local.composer = "Local"
        local.submit()
        let active = try await model.next()
        use(.openAI)
        workspace.add()
        let remote = workspace.selected
        remote.composer = "Sent"
        remote.submit()
        let call = try await model.next()
        let pending = remote.work
        remote.composer = "Private"
        workspace.useOffline()
        #expect(remote.phase == .stopped)
        #expect(pending?.isCancelled == true)
        await call.emit("Late")
        call.completion.resume()
        await pending?.value
        #expect(remote.text.isEmpty)
        #expect(remote.composer == "Private")
        await active.emit("Local result")
        active.completion.resume()
        await local.work?.value
        #expect(local.phase == .completed)
        #expect(local.text == "Local result")
    }

    @Test func endSessionForgetsAllDraftsAndRevokesPendingApprovals() async throws {
        use(.openAI)
        let draft = workspace.selected
        draft.composer = "Sent"
        draft.submit()
        let call = try await model.next()
        let pending = draft.work
        await call.emit("Partial")
        draft.pause()
        draft.composer = "Private"
        workspace.endSession()
        await call.emit("Obsolete")
        call.completion.resume()
        await pending?.value
        #expect(workspace.mode == .offline)
        #expect(workspace.drafts.count == 1)
        #expect(workspace.selected.phase == .ready)
        #expect(workspace.selected.id != draft.id)
        #expect(draft.phase == .ended)
        #expect(draft.text.isEmpty && draft.composer.isEmpty && draft.instruction.isEmpty)
    }

    @Test func sessionConfigurationRequiresValidatedGatewayAndExplicitOptIn() throws {
        #expect(workspace.mode == .offline)
        let url = try #require(URL(string: "https://example.org:8080/v1/responses"))
        #expect(throws: (any Error).self) {
            try workspace.enableOpenAI(endpoint: url, model: "gpt-6.3-astra")
        }
        #expect(workspace.mode == .offline)
        let loopback = try #require(URL(string: "http://[::1]:8080/v1/responses"))
        try workspace.enableOpenAI(endpoint: loopback, model: "gpt-6.3-astra")
        #expect(workspace.mode == .openAI)
        workspace.useOffline()
        #expect(workspace.mode == .offline)
    }

    @Test func offlineCommandsOperateOnOnlyTheActiveDraft() async {
        let draft = workspace.selected
        for (instruction, expected) in [
            ("Write: Beta\nAlpha\nBeta", "Beta\nAlpha\nBeta"),
            ("去重", "Beta\nAlpha"),
            ("Sort", "Alpha\nBeta"),
            ("列表", "• Alpha\n• Beta"),
            ("写：你好。再见。", "你好。再见。"),
            ("Shorten", "你好。")
        ] {
            draft.composer = instruction
            draft.submit()
            await draft.work?.value
            #expect(draft.phase == .completed)
            #expect(draft.text == expected)
        }
    }

    @Test func contextIsLimitedToOneHostedInstructionUnderTheSameApproval() async throws {
        use(.openAI)
        let draft = workspace.selected
        for (prompt, expected) in [
            ("First", "First"),
            ("Second", "Previous instruction:\nFirst\n\nLatest instruction:\nSecond"),
            ("Third", "Previous instruction:\nSecond\n\nLatest instruction:\nThird")
        ] {
            draft.composer = prompt
            draft.submit()
            let call = try await model.next()
            #expect(call.request == DraftRequest(instruction: expected, draft: ""))
            await call.emit("Assistant output")
            call.completion.resume()
            await draft.work?.value
        }
        use(.openAI)
        draft.composer = "New approval"
        draft.submit()
        let call = try await model.next()
        #expect(call.request == DraftRequest(instruction: "New approval", draft: ""))
        await call.emit("Partial")
        call.completion.resume(throwing: CancellationError())
        await draft.work?.value
        #expect(draft.phase == .failed)
        #expect(draft.text == "Partial")
        #expect(draft.errorMessage != nil)
    }

    @Test func overLimitCorrectionKeepsInputAndDoesNotInterruptRunningTask() async throws {
        use(.openAI)
        let draft = workspace.selected
        draft.composer = "Initial"
        draft.submit()
        let call = try await model.next()
        let original = draft.work
        let tooLong = String(repeating: "中", count: 1360)
        draft.composer = tooLong
        draft.submit()
        #expect(draft.errorMessage != nil)
        #expect(draft.composer == tooLong)
        #expect(draft.phase == .running)
        #expect(draft.instruction == "Initial")
        await call.emit("Complete")
        call.completion.resume()
        await original?.value
        #expect(draft.text == "Complete")
    }
}
