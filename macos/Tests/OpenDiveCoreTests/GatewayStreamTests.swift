import Foundation
import Testing
@testable import OpenDiveCore

@Suite("Gateway server-sent events")
struct GatewaySSETests {
    private func payloads(_ text: String) -> [String] {
        var parser = ServerSentEventParser()
        var out: [String] = []
        for byte in Array(text.utf8) {
            if let payload = parser.push(byte) { out.append(payload) }
        }
        if let payload = parser.finish() { out.append(payload) }
        return out
    }

    @Test func splitsEventsOnBlankLines() {
        let text = "event: a\ndata: {\"n\":1}\n\nevent: b\ndata: {\"n\":2}\n\n"
        #expect(payloads(text) == [#"{"n":1}"#, #"{"n":2}"#])
    }

    @Test func handlesCRLFCommentsAndMultilineData() {
        let text = ": keep-alive\r\n\r\ndata: first\r\ndata:second\r\n\r\n"
        #expect(payloads(text) == ["first\nsecond"])
    }

    @Test func flushesAnEventWithoutTheFinalBlankLine() {
        #expect(payloads("data: tail") == ["tail"])
        #expect(payloads("") == [])
    }

    @Test func keepsMultibyteCharactersIntact() {
        #expect(payloads("data: 正在打开备忘录。’\n\n") == ["正在打开备忘录。’"])
    }

    @Test func readsTheRecordedFixture() {
        let all = payloads(GatewayFixtures.text)
        #expect(all.count == 21)
        #expect(all.first?.contains(#""type":"response.created""#) == true)
        #expect(all.last?.contains(#""type":"response.completed""#) == true)
    }
}

@Suite("Gateway stream decoder")
struct GatewayDecoderTests {
    private func decodeAll(_ sse: String) throws -> [GatewayEvent] {
        var parser = ServerSentEventParser()
        var decoder = GatewayStreamDecoder()
        var events: [GatewayEvent] = []
        var payloads: [String] = []
        for byte in Array(sse.utf8) {
            if let payload = parser.push(byte) { payloads.append(payload) }
        }
        if let payload = parser.finish() { payloads.append(payload) }
        for payload in payloads {
            if let event = try decoder.decode(Data(payload.utf8)) { events.append(event) }
        }
        return events
    }

    private func decode(_ json: String) throws -> GatewayEvent? {
        var decoder = GatewayStreamDecoder()
        return try decoder.decode(Data(json.utf8))
    }

    @Test func decodesARecordedStepReply() throws {
        let events = try decodeAll(GatewayFixtures.text)
        #expect(events.first == .created(responseID: "resp_008d51e09e152970016b21125dc0a487d1afce009b5f874a6b"))
        let text = events.compactMap { event -> String? in
            if case .textDelta(let delta) = event { return delta }
            return nil
        }.joined()
        #expect(text == "open \"Notes\"\nI can’t open Notes directly from here.")
        guard case .completed(let completion) = events.last else {
            Issue.record("last event is not completion")
            return
        }
        #expect(completion.responseID == "resp_008d51e09e152970016b21125dc0a487d1afce009b5f874a6b")
        #expect(completion.status == "completed")
        #expect(completion.usage == GatewayUsage(inputTokens: 3507, cachedInputTokens: 3456, outputTokens: 17))
        #expect(completion.serviceTier == "default")
    }

    @Test func decodesARecordedFunctionCallOnce() throws {
        let events = try decodeAll(GatewayFixtures.functionCall)
        let calls = events.compactMap { event -> GatewayFunctionCall? in
            if case .functionCall(let call) = event { return call }
            return nil
        }
        #expect(calls.count == 1, "arguments.done and output_item.done describe the same call")
        #expect(calls.first?.name == "open_app")
        #expect(calls.first?.callID.hasPrefix("call_") == true)
        #expect(calls.first?.arguments == #"{"name":"Notes"}"#)
        guard case .completed = events.last else {
            Issue.record("missing completion")
            return
        }
    }

    @Test func decodesARecordedStagingReply() throws {
        let events = try decodeAll(GatewayFixtures.staged)
        #expect(events.count == 2)
        guard case .created(let created) = events.first, case .completed(let completion) = events.last else {
            Issue.record("unexpected events \(events)")
            return
        }
        #expect(created == completion.responseID)
    }

    @Test func emitsAFunctionCallFromArgumentsDoneWhenTheItemIsKnown() throws {
        var decoder = GatewayStreamDecoder()
        let added = #"{"type":"response.output_item.added","item":{"type":"function_call","id":"fc_1","call_id":"call_9","name":"wait","arguments":""}}"#
        let done = #"{"type":"response.function_call_arguments.done","item_id":"fc_1","arguments":"{\"ms\":5}"}"#
        let itemDone = #"{"type":"response.output_item.done","item":{"type":"function_call","id":"fc_1","call_id":"call_9","name":"wait","arguments":"{\"ms\":5}"}}"#
        #expect(try decoder.decode(Data(added.utf8)) == nil)
        #expect(try decoder.decode(Data(done.utf8)) == .functionCall(GatewayFunctionCall(callID: "call_9", name: "wait", arguments: #"{"ms":5}"#)))
        #expect(try decoder.decode(Data(itemDone.utf8)) == nil)
    }

    @Test func ignoresEventsItDoesNotNeed() throws {
        #expect(try decode(#"{"type":"response.in_progress","response":{"id":"r"}}"#) == nil)
        #expect(try decode(#"{"type":"response.reasoning_summary_text.delta","delta":"x"}"#) == nil)
        #expect(try decode(#"{"type":"response.output_text.done","text":"x"}"#) == nil)
    }

    @Test func treatsAnIncompleteResponseAsFinished() throws {
        let event = try decode(#"{"type":"response.incomplete","response":{"id":"r1","status":"incomplete"}}"#)
        #expect(event == .completed(GatewayCompletion(responseID: "r1", status: "incomplete", usage: nil, serviceTier: nil)))
    }

    @Test func throwsForFailedResponsesAndErrorEvents() {
        #expect(throws: GatewayError.server(status: nil, code: "server_error", message: "boom")) {
            try decode(#"{"type":"response.failed","response":{"id":"r","status":"failed","error":{"code":"server_error","message":"boom"}}}"#)
        }
        #expect(throws: GatewayError.previousResponseNotFound) {
            try decode(#"{"type":"error","error":{"code":"previous_response_not_found","message":"not found","type":"invalid_request_error"}}"#)
        }
        #expect(throws: GatewayError.server(status: nil, code: "rate_limit_exceeded", message: "slow down")) {
            try decode(#"{"type":"error","code":"rate_limit_exceeded","message":"slow down"}"#)
        }
        #expect(throws: GatewayError.self) { try decode("not json") }
        #expect(throws: GatewayError.self) { try decode(#"{"type":"response.created","response":{}}"#) }
    }

    // MARK: HTTP error bodies

    @Test func mapsRecordedHTTPErrors() {
        #expect(GatewayError(status: 400, body: Data(GatewayFixtures.previousMissing.utf8)) == .previousResponseNotFound)
        let audio = GatewayError(status: 400, body: Data(GatewayFixtures.badAudio.utf8))
        guard case .rejected(400, "invalid_audio_data", let message) = audio else {
            Issue.record("unexpected \(audio)")
            return
        }
        #expect(message.contains("audio"))
    }

    @Test func mapsStatusCodes() {
        #expect(GatewayError(status: 401, body: Data()) == .unauthorized(status: 401))
        #expect(GatewayError(status: 403, body: Data("{}".utf8)) == .unauthorized(status: 403))
        #expect(GatewayError(status: 429, body: Data(), retryAfter: 2) == .rateLimited(retryAfter: 2))
        #expect(GatewayError(status: 502, body: Data("Bad gateway".utf8)) == .server(status: 502, code: nil, message: "Bad gateway"))
        #expect(GatewayError.unauthorized(status: 401).isTransient == false)
        #expect(GatewayError.server(status: 502, code: nil, message: "").isTransient)
        #expect(GatewayError.unreachable("refused").isTransient)
    }
}
