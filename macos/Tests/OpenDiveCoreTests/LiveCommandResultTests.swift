import Foundation
import Testing
@testable import OpenDiveCore

@Suite("Live command results")
struct LiveCommandResultTests {
    private func object(_ data: Data) throws -> [String: Any] {
        try #require(JSONSerialization.jsonObject(with: data) as? [String: Any])
    }

    private func result(_ input: LiveInputResult) -> LiveCommandResult {
        LiveCommandResult(commandID: "cmd_1", result: input)
    }

    @Test func everyClientMessageCarriesItsEventID() throws {
        let clear = try object(LiveClientMessage.audioClear.encoded(eventID: "evt_1"))
        #expect(clear["event_id"] as? String == "evt_1")
        #expect(clear["type"] as? String == "audio_clear")

        let text = try object(LiveClientMessage.textAppend("Hello").encoded(eventID: "evt_2"))
        #expect(text["event_id"] as? String == "evt_2")
        #expect(text["type"] as? String == "input.text.append")
        #expect(text["text"] as? String == "Hello")
    }

    @Test func eventIDsAreUnique() {
        let ids = (0..<100).map { _ in LiveClientMessage.makeEventID() }
        #expect(Set(ids).count == 100)
        #expect(ids.allSatisfy { $0.hasPrefix("evt_") })
    }

    @Test func succeededResultsCarryOnlyTheCommandAndStatus() throws {
        let message = LiveClientMessage.commandResults([result(.done("clicked"))])
        let body = try object(message.encoded(eventID: "evt_3"))
        #expect(body["type"] as? String == "computer.command.results")
        let results = try #require(body["results"] as? [[String: Any]])
        #expect(results.count == 1)
        #expect(results[0].keys.sorted() == ["command_id", "status"])
        #expect(results[0]["command_id"] as? String == "cmd_1")
        #expect(results[0]["status"] as? String == "succeeded")
    }

    @Test func otherResultsCarryACode() throws {
        let message = LiveClientMessage.commandResults([result(.skipped(.staleFrame))])
        let body = try object(message.encoded(eventID: "evt_4"))
        let results = try #require(body["results"] as? [[String: Any]])
        #expect(results[0]["status"] as? String == "skipped")
        #expect(results[0]["code"] as? String == "stale_context")
    }

    @Test func mapsInputResultsToStatusesAndCodes() {
        let cases: [(LiveInputResult, LiveCommandStatus, String?)] = [
            (.done("moved"), .succeeded, nil),
            (.interrupted, .interrupted, "user_input"),
            (.skipped(.userInControl), .skipped, "user_input"),
            (.skipped(.staleFrame), .skipped, "stale_context"),
            (.skipped(.cancelledByService), .skipped, "cancelled"),
            (.blocked(.unsupported("computer.rect")), .failed, "unsupported"),
            (.blocked(.unknownKey("hyper")), .failed, "invalid_command"),
            (.blocked(.openDiveIsFrontmost), .failed, "opendive_frontmost"),
            (.blocked(.ownWindow), .failed, "opendive_window"),
            (.blocked(.secureField), .failed, "secure_field"),
            (.blocked(.sensitiveControl), .failed, "sensitive_control"),
            (.blocked(.destinationChanged), .failed, "destination_changed"),
            (.blocked(.noFrame), .failed, "no_frame"),
            (.blocked(.accessibilityMissing), .failed, "accessibility_missing"),
        ]
        for (input, status, code) in cases {
            let mapped = result(input)
            #expect(mapped.status == status, "\(input)")
            #expect(mapped.code == code, "\(input)")
        }
    }

    @Test func codesUseTheAcceptedFormat() {
        let inputs: [LiveInputResult] = [
            .interrupted, .skipped(.userInControl), .skipped(.staleFrame), .skipped(.cancelledByService),
            .blocked(.unsupported("x")), .blocked(.unknownKey("x")), .blocked(.openDiveIsFrontmost),
            .blocked(.ownWindow), .blocked(.secureField), .blocked(.sensitiveControl),
            .blocked(.destinationChanged), .blocked(.noFrame), .blocked(.accessibilityMissing),
        ]
        for input in inputs {
            let code = result(input).code ?? ""
            #expect(!code.isEmpty && code.count < 64, "\(input)")
            #expect(code.allSatisfy { $0.isLowercase || $0.isNumber || $0 == "_" || $0 == "-" }, "\(input)")
        }
    }

    @Test func describesItselfForTheSessionRecord() {
        let failed = LiveCommandResult(commandID: "c1", result: .blocked(.secureField))
        #expect(failed.recordMeta == ["command_id": .string("c1"), "status": .string("failed"), "code": .string("secure_field")])
        let done = LiveCommandResult(commandID: "c2", result: .done("typed"))
        #expect(done.recordMeta == ["command_id": .string("c2"), "status": .string("succeeded")])
    }

    @Test func commandsThatAreNotExecutedStillGetAResult() {
        #expect(LiveCommandResult(commandID: "a", notExecuted: "computer.label").status == .succeeded)
        #expect(LiveCommandResult(commandID: "a", notExecuted: "label").status == .succeeded)
        #expect(LiveCommandResult(commandID: "a", notExecuted: "computer.clear").status == .succeeded)
        #expect(LiveCommandResult(commandID: "a", notExecuted: "computer.cancelConfirmation").status == .succeeded)
        let fill = LiveCommandResult(commandID: "a", notExecuted: "computer.fill")
        #expect(fill.status == .failed)
        #expect(fill.code == "unsupported")
        let confirm = LiveCommandResult(commandID: "a", notExecuted: "computer.confirm")
        #expect(confirm.status == .skipped)
        #expect(confirm.code == "not_confirmed")
    }
}

@Suite("Live service acknowledgements and errors")
struct LiveServiceErrorTests {
    @Test func decodesInputAcceptedWithItsClientEventID() throws {
        let event = try LiveServerEvent.decode(Data(#"""
        {"event_id":"event_1","type":"input.accepted","client_event_id":"evt_9","delivery":"inference_transport"}
        """#.utf8))
        guard case .accepted(let raw) = event else {
            Issue.record("Expected input.accepted")
            return
        }
        #expect(raw["client_event_id"]?.stringValue == "evt_9")
    }

    @Test func errorsAboutAClientMessageKeepItsEventIDAndKeepTheSession() throws {
        let event = try LiveServerEvent.decode(Data(#"""
        {"type":"error","error":{"type":"invalid_request_error","code":"invalid_event","message":"Expected a valid computer-profile event.","param":null,"client_event_id":"evt_7"}}
        """#.utf8))
        guard case .serviceError(let error) = event else {
            Issue.record("Expected error")
            return
        }
        #expect(error.clientEventID == "evt_7")
        #expect(!error.endsSession)
    }

    @Test func pendingLimitErrorsKeepTheSession() throws {
        let event = try LiveServerEvent.decode(Data(#"""
        {"type":"error","error":{"type":"invalid_request_error","code":"limit_exceeded","message":"Too many desktop commands are awaiting results.","param":null}}
        """#.utf8))
        guard case .serviceError(let error) = event else {
            Issue.record("Expected error")
            return
        }
        #expect(error.clientEventID == nil)
        #expect(!error.endsSession)
    }

    @Test func otherErrorsEndTheSession() throws {
        let event = try LiveServerEvent.decode(Data(#"""
        {"type":"error","error":{"type":"server_error","code":"internal","message":"Something broke."}}
        """#.utf8))
        guard case .serviceError(let error) = event else {
            Issue.record("Expected error")
            return
        }
        #expect(error.endsSession)
    }
}
