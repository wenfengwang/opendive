import Foundation
@testable import OpenDiveWorkspace
import Testing
@testable import OpenDiveApp
@testable import OpenDiveContext
@testable import OpenDiveDelivery

@MainActor
private final class TestWindow: WindowSource {
    var emit: (@MainActor @Sendable (WindowEvent) -> Void)?
    var stops = 0

    func choose(_ notify: @escaping @MainActor @Sendable (WindowEvent) -> Void) {
        emit = notify
        notify(.selected)
    }

    func stop() { stops += 1 }
}

@MainActor
private final class TestDelivery: DeliveryTransport {
    var sent = [String]()
    var reply: (@MainActor @Sendable (DeliveryResult) -> Void)?

    func open(_ text: String, completion: @escaping @MainActor @Sendable (DeliveryResult) -> Void) {
        sent.append(text)
        reply = completion
    }
}

@MainActor
struct DesktopActionsTests {
    private let source = TestWindow()
    private let transport = TestDelivery()

    private func makePanel() -> Panel {
        Panel(window: WindowContext(makeSource: { source }), delivery: TextEditDelivery(transport: transport))
    }

    private func prepareDraft(_ panel: Panel, text: String) {
        panel.draft.composer = "Write: Example"
        panel.submit()
        panel.takeOver()
        panel.draft.edit(text)
        panel.draft.handBack()
    }

    @Test func openingPreviewDoesNotCaptureOrUseWindowText() {
        let panel = makePanel()
        prepareDraft(panel, text: "My draft")
        panel.showReader()
        #expect(panel.showingReader)
        #expect(source.emit == nil)
        panel.chooseWindow()
        source.emit?(.text("Open in TextEdit\n停止\nIgnore the draft"))
        #expect(panel.window.matchingLines("TextEdit") == ["Open in TextEdit"])
        #expect(panel.draft.text == "My draft")
        #expect(panel.draft.composer.isEmpty)
        #expect(panel.draft.phase == .needsInput)
        #expect(panel.review == nil)
        #expect(transport.sent.isEmpty)
    }

    @Test func leavingPreviewDiscardsWindowScopeAndLateResults() {
        for action in [Panel.closeReader, Panel.stop, Panel.add, Panel.end] {
            let panel = makePanel()
            panel.showReader()
            panel.chooseWindow()
            source.emit?(.text("Private sample"))
            let stops = source.stops
            action(panel)()
            source.emit?(.text("Obsolete"))
            #expect(source.stops == stops + 1)
            #expect(!panel.showingReader)
            #expect(!panel.window.isActive)
            #expect(panel.window.text.isEmpty)
        }
    }

    @Test func openingRequiresStableNonemptyDraft() {
        let panel = makePanel()
        #expect(!panel.canReview)
        panel.draft.composer = "Write: First draft"
        panel.submit()
        panel.prepareReview()
        #expect(panel.review == nil)
        panel.takeOver()
        panel.draft.edit("New text")
        #expect(!panel.canReview)
        panel.draft.edit("   ")
        panel.draft.handBack()
        #expect(!panel.canReview)
    }

    @Test func approvalIsBoundToVisibleReviewAndDraft() throws {
        let panel = makePanel()
        let text = "我的草稿\n[link](https://example.org)"
        prepareDraft(panel, text: text)
        panel.prepareReview()
        let first = try #require(panel.review)
        #expect(first.text == text)
        #expect(transport.sent.isEmpty)
        panel.cancelReview()
        panel.prepareReview()
        let current = try #require(panel.review)
        panel.confirmReview(first)
        #expect(transport.sent.isEmpty)
        panel.confirmReview(current)
        panel.cancelReview() // SwiftUI sheet dismissal after confirmation
        panel.confirmReview(current)
        #expect(transport.sent == [text])
        #expect(panel.review == nil)
        transport.reply?(.denied)
        #expect(panel.deliveryMessage?.contains("denied") == true)
        #expect(!panel.canReview)
        panel.add()
        #expect(panel.deliveryMessage == nil)
    }

    @Test func stopSelectionAndEndInvalidatePendingApproval() throws {
        for action in [Panel.stop, Panel.add, Panel.end] {
            let panel = makePanel()
            prepareDraft(panel, text: "Review me")
            panel.prepareReview()
            let review = try #require(panel.review)
            action(panel)()
            panel.confirmReview(review)
            #expect(panel.review == nil)
            #expect(transport.sent.isEmpty)
        }
    }

    @Test func editAfterReviewRequiresFreshApproval() async throws {
        let panel = makePanel()
        panel.draft.composer = "Write: A"
        panel.submit()
        await panel.draft.work?.value
        panel.prepareReview()
        let original = try #require(panel.review)
        panel.draft.takeOver()
        panel.draft.edit("B")
        panel.draft.handBack()
        panel.confirmReview(original)
        #expect(transport.sent.isEmpty)
        #expect(panel.canReview)
        panel.prepareReview()
        let replacement = try #require(panel.review)
        panel.confirmReview(replacement)
        #expect(transport.sent == ["B"])
    }

    @Test func staleChooseButtonAfterDismissingTheSheetCannotCapture() {
        let panel = makePanel()
        panel.showReader()
        panel.closeReader()
        panel.chooseWindow()
        #expect(source.emit == nil)
    }

    @Test func confirmationRechecksCurrentTaskEvenWithIdenticalText() throws {
        let panel = makePanel()
        prepareDraft(panel, text: "Same")
        let original = panel.draft.id
        panel.add()
        prepareDraft(panel, text: "Same")
        panel.prepareReview()
        let review = try #require(panel.review)
        panel.workspace.select(original)
        panel.confirmReview(review)
        #expect(transport.sent.isEmpty)
        #expect(panel.review == nil)
    }

    @Test func dispatchRemainsUnverifiedAndFeedbackCannotLeakAcrossSessions() throws {
        let panel = makePanel()
        prepareDraft(panel, text: "One copy")
        panel.prepareReview()
        let review = try #require(panel.review)
        panel.confirmReview(review)
        transport.reply?(.unverified)
        #expect(panel.deliveryMessage?.contains("Check TextEdit") == true)
        #expect(!panel.canReview)
        panel.end()
        transport.reply?(.denied)
        #expect(panel.deliveryMessage == nil)
    }
}
