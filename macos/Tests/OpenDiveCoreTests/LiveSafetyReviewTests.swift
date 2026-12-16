import Testing
@testable import OpenDiveCore

@Suite("Live safety review notices")
struct LiveSafetyReviewTests {
    @Test func allowedActionsNeedNoNotice() {
        #expect(LiveSafetyReview.notice(outcome: "allowed", explanation: nil) == nil)
    }

    @Test func blockedActionsSayWhatAndWhy() {
        let notice = LiveSafetyReview.notice(
            outcome: "blocked",
            explanation: "Action: Click the session bar’s Stop button.\nReason: This conflicts with the explicit instruction never to click the session bar."
        )
        #expect(notice == "Blocked: Click the session bar’s Stop button. This conflicts with the explicit instruction never to click the session bar.")
    }

    @Test func blockedWithoutAnExplanationStillSaysSo() {
        #expect(LiveSafetyReview.notice(outcome: "blocked", explanation: nil) == "Blocked by the safety review.")
    }

    @Test func freeFormExplanationsAreShownAsGiven() {
        #expect(LiveSafetyReview.notice(outcome: "blocked", explanation: "  Not allowed here. ") == "Blocked: Not allowed here.")
    }

    @Test func otherOutcomesAreNamed() {
        #expect(LiveSafetyReview.notice(outcome: "unavailable", explanation: nil) == "The safety review was unavailable, so the action did not run.")
        #expect(LiveSafetyReview.notice(outcome: "cancelled", explanation: nil) == "The safety review cancelled the action.")
        #expect(LiveSafetyReview.notice(outcome: "something_new", explanation: nil) == "Safety review: something_new.")
    }
}
