import Foundation
import OpenDiveCore
import OpenDiveSpeech
import OpenDiveWorkspace
import Testing
@testable import OpenDiveApp

@MainActor
@Suite(.timeLimit(.minutes(1)))
struct PanelTests {
    @Test func connectionRequiresApprovalAndEndsWithTheSession() throws {
        let panel = Panel()
        let address = "http://[::1]:8080/v1/responses"
        let model = "example/gpt-6.3-astra"
        #expect(panel.workspace.mode == .offline)
        #expect(!panel.connect(address: address, model: model, approved: false))
        #expect(!panel.connect(address: address + "?scope=other", model: model, approved: true))
        #expect(!panel.connect(address: address, model: "auto", approved: true))
        #expect(panel.workspace.mode == .offline)
        #expect(panel.connect(address: address, model: model, approved: true))
        #expect(panel.workspace.mode == .openAI)
        let old = panel.draft.id
        panel.draft.composer = "Local edits"
        panel.end()
        #expect(panel.draft.id != old)
        #expect(panel.workspace.mode == .offline)
        #expect(panel.workspace.drafts.count == 1)
        #expect(panel.draft.composer.isEmpty)
    }

    @Test func dictationAppendsOnlyToTheOriginalComposer() {
        let panel = Panel()
        let first = panel.draft
        first.composer = "Write:"
        panel.receive(.text("一个例子"), for: first.id)
        #expect(first.composer == "Write: 一个例子")
        #expect(first.phase == .ready)
        #expect(first.text.isEmpty)
        panel.add()
        panel.receive(.text("late"), for: first.id)
        #expect(panel.draft.composer.isEmpty)
        panel.select(first.id)
        #expect(panel.draft.composer == "Write: 一个例子")
        panel.end()
        panel.receive(.text("late"), for: first.id)
        #expect(panel.draft.composer.isEmpty)
    }

    @Test func voiceCommandsStayLocalAndFollowTheActiveTask() {
        let panel = Panel()
        let first = panel.draft
        first.composer = "Write: This is a synthetic sample"
        panel.submit()
        panel.receive(.pause, for: first.id)
        #expect(first.phase == .paused)
        panel.add()
        panel.receive(.stop, for: first.id)
        #expect(first.phase == .paused)
        panel.select(first.id)
        panel.receive(.stop, for: first.id)
        #expect(first.phase == .stopped)
        #expect(first.composer.isEmpty)
        #expect(!first.canCompose)
    }

    @Test func editedTextStaysProtectedAfterHandBack() {
        let panel = Panel()
        let draft = panel.draft
        draft.composer = "Write: Sample draft"
        panel.submit()
        panel.takeOver()
        #expect(!draft.canCompose)
        draft.edit("Keep my work")
        draft.handBack()
        #expect(draft.phase == .needsInput)
        #expect(!draft.canCompose)
        #expect(draft.canStop)
        panel.stop()
        #expect(draft.text == "Keep my work")
    }

    @Test func saveCopyOnlyIncludesStableDraftText() {
        let panel = Panel()
        #expect(!panel.hasContent)
        #expect(panel.draft.exportData == nil)
        panel.draft.composer = "Write: Example"
        #expect(panel.hasContent)
        panel.submit()
        #expect(panel.draft.exportData == nil)
        panel.takeOver()
        let text = "我的草稿\nUnicode 🌊\n"
        panel.draft.edit(text)
        panel.draft.handBack()
        #expect(panel.draft.exportData == Data(text.utf8))
        #expect(panel.hasContent)
        panel.end()
        #expect(!panel.hasContent)
    }
}
