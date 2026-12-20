import Foundation
import Testing
@testable import OpenDiveCore

@Suite("Live action gate")
struct LiveActionGateTests {
    private let t0 = Date(timeIntervalSince1970: 1_800_000_000)

    @Test func runsCommandsWhileTheUserIsAway() {
        var gate = LiveActionGate()
        let skip = gate.admit("a", capturedAt: t0)
        #expect(skip == nil)
    }

    @Test func rejectsCommandsWhileTheUserIsInControl() {
        var gate = LiveActionGate()
        _ = gate.userTookControl()
        let skip = gate.admit("a", capturedAt: t0)
        #expect(skip == .userInControl)
    }

    @Test func takingControlReportsTheRunningCommand() {
        var gate = LiveActionGate()
        _ = gate.admit("a", capturedAt: t0)
        let interrupted = gate.userTookControl()
        #expect(interrupted == "a")
        let idle = gate.userTookControl()
        #expect(idle == nil)
    }

    @Test func afterReleaseOnlyFreshPicturesCount() {
        var gate = LiveActionGate()
        _ = gate.userTookControl()
        gate.userReleasedControl(at: t0.addingTimeInterval(10))
        let stale = gate.admit("old", capturedAt: t0.addingTimeInterval(9))
        let fresh = gate.admit("new", capturedAt: t0.addingTimeInterval(10.2))
        #expect(stale == .staleFrame)
        #expect(fresh == nil)
    }

    @Test func commandsWithoutACaptureTimeRunWhenTheUserIsAway() {
        var gate = LiveActionGate()
        _ = gate.userTookControl()
        gate.userReleasedControl(at: t0)
        let skip = gate.admit("a", capturedAt: nil)
        #expect(skip == nil)
    }

    @Test func serviceCancellationSkipsAQueuedCommand() {
        var gate = LiveActionGate()
        let queued = gate.enqueue("a")
        let running = gate.cancel("a")
        let duplicate = gate.enqueue("a")
        let skip = gate.admit("a", capturedAt: t0)
        let rerun = gate.admit("a", capturedAt: t0)
        #expect(queued)
        #expect(!running)
        #expect(!duplicate)
        #expect(skip == .cancelledByService)
        #expect(rerun == nil)
    }

    @Test func serviceCancellationReportsTheRunningCommand() {
        var gate = LiveActionGate()
        _ = gate.admit("a", capturedAt: t0)
        let running = gate.cancel("a")
        gate.finish("a")
        let afterFinish = gate.cancel("a")
        let reused = gate.admit("a", capturedAt: t0)
        #expect(running)
        #expect(!afterFinish)
        #expect(reused == nil)
    }

    @Test func resetForgetsCancellationsAndControl() {
        var gate = LiveActionGate()
        _ = gate.enqueue("a")
        _ = gate.cancel("a")
        _ = gate.userTookControl()
        gate.reset()
        let skip = gate.admit("a", capturedAt: t0)
        #expect(skip == nil)
    }

    @Test func pointerPressesFromBeforeADrawingChangeAreStale() {
        var gate = LiveActionGate()
        gate.drawingsChanged(decidedAt: t0.addingTimeInterval(5))
        let stale = gate.admit("old", capturedAt: t0.addingTimeInterval(4), pressesPointer: true)
        let sameFrame = gate.admit("same", capturedAt: t0.addingTimeInterval(5), pressesPointer: true)
        let fresh = gate.admit("new", capturedAt: t0.addingTimeInterval(6), pressesPointer: true)
        #expect(stale == .staleFrame)
        #expect(sameFrame == nil)
        #expect(fresh == nil)
    }

    @Test func drawingChangesDoNotHoldBackOtherCommands() {
        var gate = LiveActionGate()
        gate.drawingsChanged(decidedAt: t0.addingTimeInterval(5))
        let typing = gate.admit("text", capturedAt: t0, pressesPointer: false)
        let unknownFrame = gate.admit("click", capturedAt: nil, pressesPointer: true)
        #expect(typing == nil)
        #expect(unknownFrame == nil)
    }

    @Test func theLatestDrawingChangeCounts() {
        var gate = LiveActionGate()
        gate.drawingsChanged(decidedAt: t0.addingTimeInterval(8))
        gate.drawingsChanged(decidedAt: t0.addingTimeInterval(3))
        let skip = gate.admit("a", capturedAt: t0.addingTimeInterval(7), pressesPointer: true)
        #expect(skip == .staleFrame)
        gate.reset()
        let afterReset = gate.admit("a", capturedAt: t0.addingTimeInterval(7), pressesPointer: true)
        #expect(afterReset == nil)
    }

    @Test func clicksAndDragsPressThePointer() {
        #expect(LiveComputerCommand.click(button: .left, count: 1, x: nil, y: nil).pressesPointer)
        #expect(LiveComputerCommand.drag(button: .left, x: nil, y: nil).pressesPointer)
        #expect(!LiveComputerCommand.move(x: nil, y: nil).pressesPointer)
        #expect(!LiveComputerCommand.text("hi").pressesPointer)
        #expect(!LiveComputerCommand.scroll(dx: 0, dy: 1).pressesPointer)
    }

    @Test func staleDrawingContextIsReportedAsStaleContext() {
        #expect(LiveCommandResult(commandID: "a", result: .skipped(.staleFrame)).code == "stale_context")
    }

    @Test func aDisplaySwitchRejectsCommandsFromEarlierFrames() {
        var gate = LiveActionGate()
        gate.displaySwitching(to: 1)
        gate.displayShown(generation: 1, since: t0)
        let stale = gate.admit("old", capturedAt: t0.addingTimeInterval(-0.05))
        let fresh = gate.admit("new", capturedAt: t0)
        #expect(stale == .staleFrame)
        #expect(fresh == nil)
    }

    @Test func untilTheNewLayoutIsShownEveryCapturedCommandIsStale() {
        var gate = LiveActionGate()
        gate.displaySwitching(to: 1)
        let pending = gate.admit("a", capturedAt: t0.addingTimeInterval(60))
        #expect(pending == .staleFrame)
    }

    @Test func anOlderLayoutBeingShownDoesNotLiftTheFence() {
        var gate = LiveActionGate()
        gate.displaySwitching(to: 1)
        gate.displaySwitching(to: 2)
        gate.displayShown(generation: 1, since: t0)
        let early = gate.admit("a", capturedAt: t0.addingTimeInterval(1))
        gate.displayShown(generation: 2, since: t0.addingTimeInterval(2))
        let between = gate.admit("b", capturedAt: t0.addingTimeInterval(1.5))
        let after = gate.admit("c", capturedAt: t0.addingTimeInterval(2.1))
        #expect(early == .staleFrame)
        #expect(between == .staleFrame)
        #expect(after == nil)
    }

    @Test func theLaterOfTheReleaseAndSwitchFencesApplies() {
        var gate = LiveActionGate()
        gate.displaySwitching(to: 1)
        gate.displayShown(generation: 1, since: t0)
        _ = gate.userTookControl()
        gate.userReleasedControl(at: t0.addingTimeInterval(5))
        let beforeRelease = gate.admit("a", capturedAt: t0.addingTimeInterval(3))
        #expect(beforeRelease == .staleFrame)
        gate.displaySwitching(to: 2)
        gate.displayShown(generation: 2, since: t0.addingTimeInterval(8))
        let beforeSwitch = gate.admit("b", capturedAt: t0.addingTimeInterval(6))
        let afterBoth = gate.admit("c", capturedAt: t0.addingTimeInterval(9))
        #expect(beforeSwitch == .staleFrame)
        #expect(afterBoth == nil)
    }

    @Test func commandsWithoutACaptureTimeAreNotFencedBySwitches() {
        var gate = LiveActionGate()
        gate.displaySwitching(to: 1)
        let skip = gate.admit("a", capturedAt: nil)
        #expect(skip == nil)
    }

    @Test func resetForgetsDisplaySwitches() {
        var gate = LiveActionGate()
        gate.displaySwitching(to: 3)
        gate.reset()
        let skip = gate.admit("a", capturedAt: t0)
        #expect(skip == nil)
        gate.displaySwitching(to: 1)
        gate.displayShown(generation: 1, since: t0)
        let fresh = gate.admit("b", capturedAt: t0)
        #expect(fresh == nil)
    }

    @Test func captureTimesConvertFromNTPMilliseconds() {
        let date = LiveCaptureTime.date(ntpMilliseconds: 4_006_363_027_617)
        #expect(abs(date.timeIntervalSince1970 - 1_797_374_227.617) < 0.001)
    }

    @Test func eventExposesReadyCommandIDsCaptureTimesAndCancellations() throws {
        let event = try LiveServerEvent.decode(Data(#"""
        {"type":"computer.commands","updates":[
          {"op":"ready","command_id":"a","input_video_capture_ntp_ms":4006363027617,"command":{"type":"computer.move","at":[1,2]}},
          {"op":"cancelled","command_id":"b"},
          {"op":"begin","command_id":"c","command":{"type":"computer.text","text":""}},
          {"op":"ready","command":{"type":"computer.click"}}
        ]}
        """#.utf8))
        #expect(event.readyUpdates.map(\.commandID) == ["a", nil])
        #expect(event.readyUpdates.map(\.command.type) == ["computer.move", "computer.click"])
        #expect(event.readyUpdates.map(\.capturedAt) == [LiveCaptureTime.date(ntpMilliseconds: 4_006_363_027_617), nil])
        #expect(event.cancelledCommandIDs == ["b"])
    }
}
