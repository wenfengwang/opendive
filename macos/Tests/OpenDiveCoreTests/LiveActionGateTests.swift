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
        let running = gate.cancel("a")
        let skip = gate.admit("a", capturedAt: t0)
        let rerun = gate.admit("a", capturedAt: t0)
        #expect(!running)
        #expect(skip == .cancelledByService)
        #expect(rerun == nil)
    }

    @Test func serviceCancellationReportsTheRunningCommand() {
        var gate = LiveActionGate()
        _ = gate.admit("a", capturedAt: t0)
        let running = gate.cancel("a")
        gate.finish("a")
        let afterFinish = gate.cancel("a")
        #expect(running)
        #expect(!afterFinish)
    }

    @Test func resetForgetsCancellationsAndControl() {
        var gate = LiveActionGate()
        _ = gate.cancel("a")
        _ = gate.userTookControl()
        gate.reset()
        let skip = gate.admit("a", capturedAt: t0)
        #expect(skip == nil)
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
