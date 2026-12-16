import Foundation
import Testing
@testable import OpenDiveCore

@Suite("Ending the session by command")
struct LiveSessionEndTests {
    private func commands(_ json: String) throws -> [LiveComputerCommand] {
        let event = try LiveServerEvent.decode(Data(json.utf8))
        return event.readyCommands.compactMap(LiveComputerCommand.parse)
    }

    @Test func parsesTheEndingCommands() throws {
        let parsed = try commands(#"""
        {"type":"computer.commands","updates":[
          {"op":"ready","command_id":"a","command":{"type":"computer.stop"}},
          {"op":"ready","command_id":"b","command":{"type":"computer.hangup"}},
          {"op":"ready","command_id":"c","command":{"type":"computer.finish"}}
        ]}
        """#)
        #expect(parsed == [.stop, .hangup, .finish])
    }

    @Test func onlyStopHangupAndFinishEndTheSession() {
        #expect(LiveComputerCommand.stop.endsSession)
        #expect(LiveComputerCommand.hangup.endsSession)
        #expect(LiveComputerCommand.finish.endsSession)
        #expect(!LiveComputerCommand.release.endsSession)
        #expect(!LiveComputerCommand.click(button: .left, count: 1, x: nil, y: nil).endsSession)
        #expect(!LiveComputerCommand.sleep(milliseconds: 10).endsSession)
        #expect(!LiveComputerCommand.unsupported(type: "computer.end").endsSession)
    }

    @Test func endingIsReportedAsSucceeded() {
        let result = LiveCommandResult(commandID: "a", result: LiveComputerCommand.sessionEndedResult)
        #expect(result.status == .succeeded)
        #expect(result.code == nil)
    }
}
