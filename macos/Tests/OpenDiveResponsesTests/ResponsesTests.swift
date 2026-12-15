import Foundation
import Network
import OpenDiveCore
import Testing
@testable import OpenDiveResponses

private let prompt = "Write a sample introduction."
private let input = DraftRequest(instruction: prompt, draft: "Never transmit this draft")
private let delta = "data: {\"type\":\"response.output_text.delta\",\"delta\":\"一\"}\n\n"
private let done = """
    data: {"type":"response.completed","response":{"status":"completed","model":"gpt-6.3-astra","usage":{"input_tokens":8,"output_tokens":2}}}


    """
private let endpoint = URL(string: "http://[::1]:8080/v1/responses")!
private let route = "sample/gpt-6.3-astra"

/// Serves one piece of text, then stalls until cancellation. Never opens a socket.
private final class StalledStream: URLProtocol, @unchecked Sendable {
    static let closed = AsyncStream.makeStream(of: Void.self)

    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }

    override func startLoading() {
        let response = HTTPURLResponse(
            url: endpoint, statusCode: 200, httpVersion: nil,
            headerFields: ["Content-Type": "text/event-stream"]
        )!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data(delta.utf8))
    }

    override func stopLoading() {
        Self.closed.continuation.yield(())
    }
}

@Suite(.timeLimit(.minutes(1)))
struct ResponsesTests {
    @Test func sendsOnlyTheApprovedInputAndFixedOptions() throws {
        let gateway = try Gateway(endpoint: endpoint, model: route)
        let request = try gateway.request(for: input.instruction)
        #expect(request.url == endpoint)
        #expect(request.httpMethod == "POST")
        #expect(request.value(forHTTPHeaderField: "Content-Type") == "application/json")
        #expect(request.value(forHTTPHeaderField: "Accept") == "text/event-stream")
        #expect(request.value(forHTTPHeaderField: "Authorization") == nil)
        let data = try #require(request.httpBody)
        let body = try #require(JSONSerialization.jsonObject(with: data) as? [String: Any])
        #expect(Set(body.keys) == ["model", "input", "stream", "store", "reasoning", "max_output_tokens"])
        #expect(body["input"] as? String == prompt)
        #expect(body["model"] as? String == route)
        #expect(body["stream"] as? Bool == true)
        #expect(body["store"] as? Bool == false)
        #expect(body["max_output_tokens"] as? Int == 2048)
        #expect(body["reasoning"] as? [String: String] == ["effort": "max"])
    }

    @Test func acceptsNumericIPv4Loopback() throws {
        let host = IPv4Address.loopback.debugDescription
        let url = try #require(URL(string: "http://\(host):8080/v1/responses"))
        _ = try ResponsesModel(endpoint: url, model: "gpt-6.3-astra", approvedInstructions: [])
    }

    @Test func rejectsUnexpectedDestinationsAndModels() throws {
        let base = "http://[::1]:8080"
        for address in [
            "http://example.org:80/v1/responses", "http://[::1]/v1/responses",
            "http://name@[::1]:8080/v1/responses", "http://[::1]:0/v1/responses",
            base + "/v1/responses?x=1", base + "/v1/responses#x", base + "/other",
            base + "/%761/responses", "file://[::1]:8080/v1/responses",
        ] {
            let url = try #require(URL(string: address))
            #expect(throws: ResponsesError.configuration) {
                try ResponsesModel(endpoint: url, model: route, approvedInstructions: [])
            }
        }
        for name in ["other", "other-gpt-6.3-astra", "a/b/gpt-6.3-astra", "a b/gpt-6.3-astra"] {
            #expect(throws: ResponsesError.configuration) {
                try ResponsesModel(endpoint: endpoint, model: name, approvedInstructions: [])
            }
        }
    }

    @Test func deniesUnapprovedReusedAndRevokedInputs() async throws {
        let model = ResponsesModel(fixtures: [prompt: Data((delta + done).utf8), "next": Data()])
        let changed = DraftRequest(instruction: prompt + " ", draft: "")
        await #expect(throws: ResponsesError.denied) { try await model.generate(changed) { _ in } }
        try await model.generate(input) { _ in }
        await #expect(throws: ResponsesError.denied) { try await model.generate(input) { _ in } }
        await model.revoke()
        let next = DraftRequest(instruction: "next", draft: "")
        await #expect(throws: ResponsesError.denied) { try await model.generate(next) { _ in } }
    }

    @Test func streamsOrderedUnicodeIntoTheHarnessAndReportsUsage() async throws {
        let body = ": keep-alive\r\n\r\nevent: response.output_text.delta\r\n"
            + delta.replacingOccurrences(of: "\n", with: "\r\n")
            + "data: {\"type\":\"response.output_text.delta\",\n"
            + "data: \"delta\":\"句。\"}\n\n" + done
        let model = ResponsesModel(fixtures: [prompt: Data(body.utf8)])
        let harness = DraftHarness(model: model)
        let updates = await harness.updates()
        await harness.start(prompt)
        for await snapshot in updates where snapshot.phase != .ready && snapshot.phase != .running {
            #expect(snapshot.phase == .completed)
            #expect(snapshot.draft == "一句。")
            let usage = try #require(await model.usage(for: prompt))
            #expect(usage.inputTokens == 8)
            #expect(usage.outputTokens == 2)
            return
        }
        Issue.record("No terminal snapshot")
    }

    @Test func httpErrorsAndUnexpectedContentFailBeforeParsing() throws {
        for (status, mime) in [(301, "text/event-stream"), (403, "text/event-stream"), (200, "text/html")] {
            let response = try #require(HTTPURLResponse(
                url: endpoint, statusCode: status, httpVersion: nil,
                headerFields: ["Content-Type": mime]
            ))
            #expect(throws: ResponsesError.transport) { try Gateway.check(response) }
        }
    }

    @Test func requiresSuccessfulTerminalEventAndValidModel() async {
        for body in [
            delta.replacingOccurrences(of: "一", with: "   ") + done,
            delta, done, delta + "data: [DONE]\n\n", delta + "data: broken\n\n" + done,
            delta + "data: {\"type\":\"response.refusal.delta\"}\n\n" + done,
            delta + "data: {\"type\":\"error\",\"message\":\"private\"}\n\n" + done,
            delta + "data: {\"type\":\"response.failed\"}\n\n" + done,
            delta + "data: {\"type\":\"response.incomplete\"}\n\n" + done,
            delta + done.replacingOccurrences(of: "gpt-6.3-astra", with: "other"),
            delta + done.replacingOccurrences(of: "\"completed\"", with: "\"incomplete\""),
            delta + done.trimmingCharacters(in: .newlines),
            String(repeating: "x", count: 300_000) + "\n\n" + delta + done,
        ] {
            let model = ResponsesModel(fixtures: [prompt: Data(body.utf8)])
            await #expect(throws: ResponsesError.self) { try await model.generate(input) { _ in } }
            #expect(await model.usage(for: prompt) == nil)
            await #expect(throws: ResponsesError.denied) { try await model.generate(input) { _ in } }
        }
    }

    @Test func cancellationClosesAStalledURLSessionStream() async throws {
        let gateway = try Gateway(endpoint: endpoint, model: route)
        let first = AsyncStream.makeStream(of: String.self)
        let task = Task {
            let config = URLSessionConfiguration.ephemeral
            config.protocolClasses = [StalledStream.self]
            return try await gateway.stream(prompt, using: config) { first.continuation.yield($0) }
        }
        var texts = first.stream.makeAsyncIterator()
        #expect(await texts.next() == "一")
        task.cancel()
        await #expect(throws: (any Error).self) { try await task.value }
        var closed = StalledStream.closed.stream.makeAsyncIterator()
        #expect(await closed.next() != nil)
    }

    @Test(arguments: [true, false])
    func cancellationInterruptsStreamingAndPreventsFurtherDeltas(revoke: Bool) async throws {
        let model = ResponsesModel(fixtures: [prompt: Data((delta + delta + done).utf8)])
        let gate = AsyncStream.makeStream(of: Void.self)
        let events = AsyncStream.makeStream(of: String.self)
        let task = Task {
            try await model.generate(input) { text in
                events.continuation.yield(text)
                for await _ in gate.stream {}
            }
        }
        var iterator = events.stream.makeAsyncIterator()
        #expect(await iterator.next() == "一")
        if revoke { await model.revoke() } else { task.cancel() }
        await #expect(throws: CancellationError.self) { try await task.value }
        events.continuation.finish()
        #expect(await iterator.next() == nil)
        #expect(await model.usage(for: prompt) == nil)
    }
}
