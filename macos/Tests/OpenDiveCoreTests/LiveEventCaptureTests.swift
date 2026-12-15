import Foundation
import Testing
@testable import OpenDiveCore

@Suite("Live event capture")
struct LiveEventCaptureTests {
    private func decode(_ json: String) throws -> LiveServerEvent {
        try LiveServerEvent.decode(Data(json.utf8))
    }

    @Test func skipsReadyPointerAndKeyboardCommands() throws {
        let event = try decode(#"""
        {"type":"computer.commands","updates":[
          {"op":"ready","command_id":"a","command":{"type":"computer.move","at":[1,2]}},
          {"op":"ready","command_id":"b","command":{"type":"computer.click","at":[1,2]}},
          {"op":"ready","command_id":"c","command":{"type":"computer.press","key":"tab"}}
        ]}
        """#)
        #expect(!event.needsRawCapture)
    }

    @Test func skipsStreamingPhasesOfHandledCommands() throws {
        let event = try decode(#"""
        {"type":"computer.commands","updates":[
          {"op":"begin","command_id":"a","command":{"type":"computer.text","text":""}},
          {"op":"delta","command_id":"a","append":"hel"}
        ]}
        """#)
        #expect(!event.needsRawCapture)
    }

    @Test func capturesDrawingAndConfirmationCommands() throws {
        for type in ["computer.label", "computer.fill", "computer.clear", "computer.confirm", "computer.cancelConfirmation"] {
            let event = try decode(#"{"type":"computer.commands","updates":[{"op":"ready","command_id":"a","command":{"type":"\#(type)"}}]}"#)
            #expect(event.needsRawCapture, "\(type)")
        }
    }

    @Test func capturesUnsupportedCommandsAndCancellations() throws {
        let unsupported = try decode(#"{"type":"computer.commands","updates":[{"op":"ready","command_id":"a","command":{"type":"computer.paint"}}]}"#)
        #expect(unsupported.needsRawCapture)
        let cancelled = try decode(#"{"type":"computer.commands","updates":[{"op":"cancelled","command_id":"a"}]}"#)
        #expect(cancelled.needsRawCapture)
        let other = try decode(#"{"type":"computer.commands","updates":[{"op":"replace","command_id":"a"}]}"#)
        #expect(other.needsRawCapture)
    }

    @Test func capturesIgnoredEventTypes() throws {
        let events = [
            #"{"type":"computer.label.updated","label":"Play 2048"}"#,
            #"{"type":"computer.safety.started","check_id":"s"}"#,
            #"{"type":"computer.safety.finished","check_id":"s","outcome":"allowed"}"#,
            #"{"type":"accepted","submission_id":"x"}"#,
            #"{"type":"session.state_snapshot"}"#,
        ]
        for json in events {
            #expect(try decode(json).needsRawCapture, "\(json)")
        }
    }

    @Test func skipsSessionCreated() throws {
        let event = try decode(#"{"type":"session.created","session":{"id":"rtc"}}"#)
        #expect(!event.needsRawCapture)
    }
}
