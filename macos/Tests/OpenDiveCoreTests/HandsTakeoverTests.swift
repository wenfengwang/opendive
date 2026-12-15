import Testing
@testable import OpenDiveCore

@Suite("Hands: takeover")
struct HandsTakeoverTests {
    @Test func physicalInputTakesControlImmediately() {
        var tracker = TakeoverTracker()
        #expect(!tracker.userIsInControl)
        let tookOver = tracker.physicalInput(at: 10)
        #expect(tookOver)
        #expect(tracker.userIsInControl)
    }

    @Test func furtherInputDoesNotTakeOverAgain() {
        var tracker = TakeoverTracker()
        _ = tracker.physicalInput(at: 10)
        let tookOverAgain = tracker.physicalInput(at: 10.5)
        #expect(!tookOverAgain)
        #expect(tracker.userIsInControl)
    }

    @Test func controlReturnsAfterQuiet() {
        var tracker = TakeoverTracker()
        _ = tracker.physicalInput(at: 10)
        _ = tracker.physicalInput(at: 11)
        let releasedEarly = tracker.check(at: 12.4)
        #expect(!releasedEarly, "only 1.4 s since the last input")
        #expect(tracker.userIsInControl)
        let released = tracker.check(at: 12.5)
        #expect(released)
        #expect(!tracker.userIsInControl)
        let releasedTwice = tracker.check(at: 13)
        #expect(!releasedTwice, "released only once")
    }

    @Test func releaseDeadlineFollowsTheLastInput() {
        var tracker = TakeoverTracker()
        #expect(tracker.releaseDeadline == nil)
        _ = tracker.physicalInput(at: 10)
        _ = tracker.physicalInput(at: 11)
        #expect(tracker.releaseDeadline == 12.5)
    }

    @Test func resetGivesControlBack() {
        var tracker = TakeoverTracker()
        _ = tracker.physicalInput(at: 10)
        tracker.reset()
        #expect(!tracker.userIsInControl)
        #expect(tracker.releaseDeadline == nil)
    }

    @Test func onlyUntaggedEventsArePhysical() {
        #expect(SyntheticInput.isPhysical(sourceUserData: 0, sourceProcessID: 0, ownProcessID: 42))
        #expect(!SyntheticInput.isPhysical(sourceUserData: SyntheticInput.sourceUserData, sourceProcessID: 0, ownProcessID: 42))
        #expect(!SyntheticInput.isPhysical(sourceUserData: 0, sourceProcessID: 42, ownProcessID: 42))
    }
}
