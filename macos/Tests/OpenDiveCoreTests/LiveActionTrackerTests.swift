import Foundation
import Testing
@testable import OpenDiveCore

@Suite("Live action cancellation")
struct LiveActionTrackerTests {
    @Test func queuedCommandCancelledBeforeItStartsIsSkipped() {
        var tracker = LiveActionTracker()
        let wasRunning = tracker.cancel("a")
        let cancelledRuns = tracker.start("a")
        let otherRuns = tracker.start("b")
        #expect(!wasRunning)
        #expect(!cancelledRuns)
        #expect(otherRuns)
    }

    @Test func cancellingTheRunningCommandReportsIt() {
        var tracker = LiveActionTracker()
        let runs = tracker.start("a")
        let wasRunning = tracker.cancel("a")
        tracker.finish("a")
        let runningAfterFinish = tracker.cancel("a")
        #expect(runs)
        #expect(wasRunning)
        #expect(!runningAfterFinish)
    }

    @Test func commandsWithoutIDsAlwaysRun() {
        var tracker = LiveActionTracker()
        let first = tracker.start(nil)
        tracker.finish(nil)
        let second = tracker.start(nil)
        #expect(first)
        #expect(second)
    }

    @Test func aSkippedCommandIsForgotten() {
        var tracker = LiveActionTracker()
        _ = tracker.cancel("a")
        let skipped = tracker.start("a")
        let rerun = tracker.start("a")
        #expect(!skipped)
        #expect(rerun)
    }

    @Test func resetForgetsEverything() {
        var tracker = LiveActionTracker()
        _ = tracker.cancel("a")
        _ = tracker.start("b")
        tracker.reset()
        let previouslyCancelledRuns = tracker.start("a")
        let previouslyRunning = tracker.cancel("b")
        #expect(previouslyCancelledRuns)
        #expect(!previouslyRunning)
    }

    @Test func eventExposesReadyCommandIDsAndCancellations() throws {
        let event = try LiveServerEvent.decode(Data(#"""
        {"type":"computer.commands","updates":[
          {"op":"ready","command_id":"a","command":{"type":"computer.move","at":[1,2]}},
          {"op":"cancelled","command_id":"b"},
          {"op":"begin","command_id":"c","command":{"type":"computer.text","text":""}},
          {"op":"ready","command":{"type":"computer.click"}}
        ]}
        """#.utf8))
        #expect(event.readyUpdates.map(\.commandID) == ["a", nil])
        #expect(event.readyUpdates.map(\.command.type) == ["computer.move", "computer.click"])
        #expect(event.cancelledCommandIDs == ["b"])
    }
}
