import Foundation
import Testing
@testable import OpenDiveCore

@Suite("Live session protocol")
struct LiveProtocolTests {
    @Test func decodesSessionCreatedAndCommands() throws {
        let created = Data(#"""
        {"event_id":"event_1","type":"session.created","session":{"id":"rtc_test","computer":{"platform":"macos","keyboard":{"layout":"en-US","keys":["space","cmd"]},"drawing":{"supported":["label","fill","clear"]},"timing":{"sleep_mode":"elapsed_credit"},"capabilities":["pointer","keyboard","drawing","timing"]},"tools":[]}}
        """#.utf8)
        guard case .sessionCreated(let session) = try LiveServerEvent.decode(created) else {
            Issue.record("Expected session.created")
            return
        }
        #expect(session.sessionID == "rtc_test")
        #expect(session.computer["platform"]?.stringValue == "macos")
        #expect(session.tools.isEmpty)

        let commands = Data(#"""
        {"event_id":"event_2","type":"computer.commands","batch_seq":1,"updates":[
          {"op":"ready","command_id":"cmd_fill","input_video_capture_ntp_ms":123,"command":{"type":"computer.fill","from":[1,2],"to":[3,4],"style":{"fill":"black"}}},
          {"op":"ready","command_id":"cmd_label","input_video_capture_ntp_ms":124,"command":{"type":"computer.label","at":[20,20],"text":"Hello there.","style":{"color":"white"}}},
          {"op":"ready","command_id":"cmd_clear","command":{"type":"computer.clear"}}
        ]}
        """#.utf8)
        guard case .commands(let updates) = try LiveServerEvent.decode(commands) else {
            Issue.record("Expected computer.commands")
            return
        }
        #expect(updates.count == 3)
        #expect(updates[0].operation == .ready)
        #expect(updates[0].command?.type == "computer.fill")
        #expect(updates[0].inputVideoCaptureNTPMilliseconds == 123)
        #expect(updates[1].command?.text == "Hello there.")
        #expect(updates[1].command?.at == [20, 20])
        #expect(updates[2].command?.type == "computer.clear")
        #expect(updates[2].commandID == "cmd_clear")

        var extractor = LiveSpeechExtractor()
        let replies = extractor.consume(try LiveServerEvent.decode(commands))
        #expect(replies.map(\.text) == ["Hello there."])
        #expect(replies.first?.kind == "computer.label")
        #expect(extractor.consume(try LiveServerEvent.decode(commands)).isEmpty)
    }

    @Test func extractsOnlyReadyLabelUpdates() throws {
        let event = Data(#"""
        {"type":"computer.commands","updates":[
          {"op":"begin","command_id":"cmd_1","preview":{"text":"Hi"}},
          {"op":"delta","command_id":"cmd_1","append":" there"},
          {"op":"ready","command_id":"cmd_1","command":{"type":"computer.label","text":"Hi there"}},
          {"op":"cancelled","command_id":"cmd_2","command":{"type":"computer.label","text":"Never speak"}}
        ]}
        """#.utf8)
        var extractor = LiveSpeechExtractor()
        let replies = extractor.consume(try LiveServerEvent.decode(event))
        #expect(replies.map(\.text) == ["Hi there"])
        #expect(replies.first?.commandID == "cmd_1")
    }

    @Test func decodesLabelUpdates() throws {
        func update(_ json: String) throws -> LiveLabelUpdate? {
            guard case .labelUpdated(let update) = try LiveServerEvent.decode(Data(json.utf8)) else { return nil }
            return update
        }
        let flat = try #require(try update(#"{"type":"computer.label.updated","label_id":"status","text":"Saved","at":[5,6],"style":{"color":"red","text_style":"headline"}}"#))
        #expect(flat.labelID == "status")
        #expect(flat.text == "Saved")
        #expect(flat.at == LivePicturePoint(x: 5, y: 6))
        #expect(flat.color == .named("red"))
        #expect(flat.textStyle == .headline)

        let nested = try #require(try update(#"{"type":"computer.label.updated","label":{"id":"s","text":"Next"}}"#))
        #expect(nested.labelID == "s")
        #expect(nested.text == "Next")
        #expect(nested.at == nil && nested.color == nil && nested.textStyle == nil)

        let camel = try #require(try update(#"{"type":"computer.label.updated","labelID":"s","body":"B"}"#))
        #expect(camel.labelID == "s")
        #expect(camel.text == "B")

        let titleOnly = try #require(try update(#"{"type":"computer.label.updated","label":"Play 2048"}"#))
        #expect(titleOnly.labelID == nil)
        #expect(titleOnly.text == "Play 2048")
    }

    @Test func decodesErrorsAndUnknownEvents() throws {
        let errorData = Data(#"{"type":"error","event_id":"e","error":{"message":"A video track is required.","type":"invalid_request_error","code":"invalid_offer","param":""}}"#.utf8)
        guard case .serviceError(let error) = try LiveServerEvent.decode(errorData) else {
            Issue.record("Expected error")
            return
        }
        #expect(error.message == "A video track is required.")
        #expect(error.code == "invalid_offer")

        let unknown = Data(#"{"type":"something.new","x":1}"#.utf8)
        guard case .unknown(let type, _) = try LiveServerEvent.decode(unknown) else {
            Issue.record("Expected unknown event")
            return
        }
        #expect(type == "something.new")
    }

    @Test func encodesSessionRequestAndClientMessages() throws {
        let request = LiveSessionRequest(offerSDP: "v=0\r\n", context: "Speak briefly.")
        let body = try request.encoded()
        let object = try #require(JSONSerialization.jsonObject(with: body) as? [String: Any])
        let transport = try #require(object["transport"] as? [String: Any])
        #expect(transport["type"] as? String == "webrtc")
        #expect(transport["sdp"] as? String == "v=0\r\n")
        #expect(transport["dcid"] as? Int == 0)
        let session = try #require(object["session"] as? [String: Any])
        #expect(session["type"] as? String == "skydive")
        #expect(session["context"] as? String == "Speak briefly.")
        let computer = try #require(session["computer"] as? [String: Any])
        #expect(computer["platform"] as? String == "macos")
        let timing = try #require(computer["timing"] as? [String: Any])
        #expect(timing["client_action_freshness"] as? Bool == true)

        let noContext = try LiveSessionRequest(offerSDP: "v=0\r\n").encoded()
        let noContextObject = try #require(JSONSerialization.jsonObject(with: noContext) as? [String: Any])
        let noContextSession = try #require(noContextObject["session"] as? [String: Any])
        #expect(noContextSession["context"] == nil)

        #expect(try LiveClientMessage.audioClear.encoded(eventID: "evt_1") == Data(#"{"event_id":"evt_1","type":"audio_clear"}"#.utf8))
        let textBody = try LiveClientMessage.textAppend("Hello").encoded(eventID: "evt_2")
        let textObject = try #require(JSONSerialization.jsonObject(with: textBody) as? [String: Any])
        #expect(textObject["type"] as? String == "input.text.append")
        #expect(textObject["text"] as? String == "Hello")
    }

    @Test func rejectsOversizedContext() throws {
        let request = LiveSessionRequest(offerSDP: "v=0", context: String(repeating: "a", count: LiveSessionRequest.maximumContextBytes + 1))
        #expect(throws: LiveProtocolError.contextTooLarge(LiveSessionRequest.maximumContextBytes + 1)) {
            _ = try request.encoded()
        }
    }
}
