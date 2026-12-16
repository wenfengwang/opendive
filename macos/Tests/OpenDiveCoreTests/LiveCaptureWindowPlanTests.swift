import Testing
@testable import OpenDiveCore

@Suite("Live capture window plan")
struct LiveCaptureWindowPlanTests {
    @Test func includesWantedWindowsTheWindowListKnows() {
        let plan = LiveCaptureWindowPlan(wanted: [12, 34], available: [12, 34, 56])
        #expect(plan.included == [12, 34])
        #expect(plan.missing.isEmpty)
    }

    @Test func reportsWantedWindowsTheWindowListDoesNotKnowYet() {
        let plan = LiveCaptureWindowPlan(wanted: [12, 99], available: [12, 34])
        #expect(plan.included == [12])
        #expect(plan.missing == [99])
    }

    @Test func ignoresWindowsWithoutAWindowServerNumber() {
        let plan = LiveCaptureWindowPlan(wanted: [0, -1, 12], available: [12])
        #expect(plan.included == [12])
        #expect(plan.missing.isEmpty)
    }

    @Test func wantingNothingIncludesNothing() {
        let plan = LiveCaptureWindowPlan(wanted: [], available: [12])
        #expect(plan.included.isEmpty)
        #expect(plan.missing.isEmpty)
    }
}
