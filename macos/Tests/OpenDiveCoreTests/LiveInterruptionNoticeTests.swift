import Foundation
import Testing
@testable import OpenDiveCore

@Suite("Interruption notice")
struct LiveInterruptionNoticeTests {
    private func result(_ input: LiveInputResult, id: String = "a") -> LiveCommandResult {
        LiveCommandResult(commandID: id, result: input)
    }

    @Test func saysNothingWhenNoCommandWasSkipped() {
        var notice = LiveInterruptionNotice()
        notice.observe(result(.done("clicked")))
        #expect(notice.userReleasedControl() == nil)
    }

    @Test func tellsTheModelOnceAfterSkippedCommands() {
        var notice = LiveInterruptionNotice()
        notice.observe(result(.skipped(.userInControl), id: "a"))
        notice.observe(result(.skipped(.userInControl), id: "b"))
        #expect(notice.userReleasedControl() == LiveInterruptionNotice.text)
        #expect(notice.userReleasedControl() == nil)
    }

    @Test func countsACommandInterruptedByTheUser() {
        var notice = LiveInterruptionNotice()
        notice.observe(result(.interrupted))
        #expect(notice.userReleasedControl() == LiveInterruptionNotice.text)
    }

    @Test func ignoresSkipsThatAreNotTheUsers() {
        var notice = LiveInterruptionNotice()
        notice.observe(result(.skipped(.staleFrame)))
        notice.observe(result(.skipped(.cancelledByService)))
        notice.observe(result(.blocked(.secureField)))
        #expect(notice.userReleasedControl() == nil)
    }

    @Test func eachTakeoverIsJudgedOnItsOwn() {
        var notice = LiveInterruptionNotice()
        notice.observe(result(.skipped(.userInControl)))
        #expect(notice.userReleasedControl() != nil)
        notice.observe(result(.done("moved")))
        #expect(notice.userReleasedControl() == nil)
        notice.observe(result(.skipped(.userInControl)))
        #expect(notice.userReleasedControl() != nil)
    }

    @Test func resetForgetsSkippedCommands() {
        var notice = LiveInterruptionNotice()
        notice.observe(result(.skipped(.userInControl)))
        notice.reset()
        #expect(notice.userReleasedControl() == nil)
    }

    @Test func messageAsksForAFreshLookAndIsAValidTextMessage() throws {
        #expect(LiveInterruptionNotice.text.contains("not run"))
        #expect(LiveInterruptionNotice.text.contains("current picture"))
        let data = try LiveClientMessage.textAppend(LiveInterruptionNotice.text).encoded(eventID: "evt_1")
        let object = try #require(JSONSerialization.jsonObject(with: data) as? [String: Any])
        #expect(object["type"] as? String == "input.text.append")
        #expect(object["text"] as? String == LiveInterruptionNotice.text)
    }
}
