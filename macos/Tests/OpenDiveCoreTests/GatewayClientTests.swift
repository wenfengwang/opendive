import Foundation
import Testing
@testable import OpenDiveCore

/// Serves canned gateway replies to `URLSession`, keyed by host so tests can run in parallel.
final class GatewayStub: URLProtocol, @unchecked Sendable {
    struct Reply: Sendable {
        var status = 200
        var headers: [String: String] = ["Content-Type": "text/event-stream"]
        var body = Data()
        var error: URLError?
    }

    typealias Handler = @Sendable (_ request: URLRequest, _ body: Data, _ attempt: Int) -> Reply

    private static let lock = NSLock()
    nonisolated(unsafe) private static var handlers: [String: Handler] = [:]
    nonisolated(unsafe) private static var attempts: [String: Int] = [:]
    nonisolated(unsafe) private static var captured: [String: [(URLRequest, Data)]] = [:]

    /// A configuration whose base URL routes to `handler`.
    static func configuration(apiKey: String? = nil, handler: @escaping Handler) -> (GatewayConfiguration, URLSessionConfiguration) {
        let host = "stub-\(UUID().uuidString.lowercased()).test"
        lock.withLock { handlers[host] = handler }
        let session = URLSessionConfiguration.ephemeral
        session.protocolClasses = [GatewayStub.self]
        return (GatewayConfiguration(baseURL: URL(string: "http://\(host)/v1")!, apiKey: apiKey), session)
    }

    static func requests(for configuration: GatewayConfiguration) -> [(URLRequest, Data)] {
        lock.withLock { captured[configuration.baseURL.host ?? ""] ?? [] }
    }

    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }

    override func startLoading() {
        let host = request.url?.host ?? ""
        let body = Self.readBody(request)
        let (handler, attempt) = Self.lock.withLock { () -> (Handler?, Int) in
            let attempt = (Self.attempts[host] ?? 0) + 1
            Self.attempts[host] = attempt
            Self.captured[host, default: []].append((request, body))
            return (Self.handlers[host], attempt)
        }
        guard let handler else {
            client?.urlProtocol(self, didFailWithError: URLError(.cannotFindHost))
            return
        }
        let reply = handler(request, body, attempt)
        if let error = reply.error {
            client?.urlProtocol(self, didFailWithError: error)
            return
        }
        let response = HTTPURLResponse(url: request.url!, statusCode: reply.status, httpVersion: "HTTP/1.1", headerFields: reply.headers)!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: reply.body)
        client?.urlProtocolDidFinishLoading(self)
    }

    override func stopLoading() {}

    private static func readBody(_ request: URLRequest) -> Data {
        if let body = request.httpBody { return body }
        guard let stream = request.httpBodyStream else { return Data() }
        stream.open()
        defer { stream.close() }
        var data = Data()
        var buffer = [UInt8](repeating: 0, count: 16_384)
        while stream.hasBytesAvailable {
            let count = stream.read(&buffer, maxLength: buffer.count)
            if count <= 0 { break }
            data.append(buffer, count: count)
        }
        return data
    }
}

@Suite("Gateway client")
struct GatewayClientTests {
    private func collect(_ stream: AsyncThrowingStream<GatewayEvent, Error>) async throws -> [GatewayEvent] {
        var events: [GatewayEvent] = []
        for try await event in stream { events.append(event) }
        return events
    }

    private func json(_ data: Data) throws -> [String: Any] {
        try #require(try JSONSerialization.jsonObject(with: data) as? [String: Any])
    }

    @Test func streamsARecordedReply() async throws {
        let (configuration, session) = GatewayStub.configuration { _, _, _ in
            GatewayStub.Reply(body: Data(GatewayFixtures.text.utf8))
        }
        let client = GatewayClient(configuration: configuration, sessionConfiguration: session)
        let events = try await collect(client.stream(GatewayRequest(input: [.user([.text("Open Notes please.")])])))
        #expect(events.count == 15)
        #expect(events.first == .created(responseID: "resp_008d51e09e152970016b21125dc0a487d1afce009b5f874a6b"))

        let (request, body) = try #require(GatewayStub.requests(for: configuration).first)
        #expect(request.httpMethod == "POST")
        #expect(request.url?.path == "/v1/responses")
        #expect(request.value(forHTTPHeaderField: "Content-Type") == "application/json")
        #expect(request.value(forHTTPHeaderField: "Accept") == "text/event-stream")
        #expect(request.value(forHTTPHeaderField: "Authorization") == nil)
        #expect(try json(body)["model"] as? String == "codex/gpt-6.3-astra")
    }

    @Test func sendsTheKeyOnlyAsABearerHeader() async throws {
        let (configuration, session) = GatewayStub.configuration(apiKey: "k-123") { _, _, _ in
            GatewayStub.Reply(body: Data(GatewayFixtures.staged.utf8))
        }
        let client = GatewayClient(configuration: configuration, sessionConfiguration: session)
        _ = try await client.stage(GatewayRequest(input: [.user([.text("x")])]))
        let (request, body) = try #require(GatewayStub.requests(for: configuration).first)
        #expect(request.value(forHTTPHeaderField: "Authorization") == "Bearer k-123")
        #expect(!String(decoding: body, as: UTF8.self).contains("k-123"))
    }

    @Test func stagesWithGenerateFalseAndReturnsTheResponseID() async throws {
        let (configuration, session) = GatewayStub.configuration { _, _, _ in
            GatewayStub.Reply(body: Data(GatewayFixtures.staged.utf8))
        }
        let client = GatewayClient(configuration: configuration, sessionConfiguration: session)
        let id = try await client.stage(GatewayRequest(input: [.user([.text("Frame header only.")])], previousResponseID: "resp_0"))
        #expect(id.hasPrefix("resp_"))
        let (_, body) = try #require(GatewayStub.requests(for: configuration).first)
        let sent = try json(body)
        #expect(sent["generate"] as? Bool == false)
        #expect(sent["previous_response_id"] as? String == "resp_0")
    }

    @Test func reportsARejectedKey() async {
        let (configuration, session) = GatewayStub.configuration(apiKey: "wrong") { _, _, _ in
            GatewayStub.Reply(status: 401, headers: ["Content-Type": "application/json"],
                              body: Data(#"{"error":{"message":"Invalid key","code":"invalid_api_key"}}"#.utf8))
        }
        let client = GatewayClient(configuration: configuration, sessionConfiguration: session)
        await #expect(throws: GatewayError.unauthorized(status: 401)) {
            _ = try await collect(client.stream(GatewayRequest(input: [])))
        }
    }

    @Test func reportsALostChain() async {
        let (configuration, session) = GatewayStub.configuration { _, _, _ in
            GatewayStub.Reply(status: 400, headers: ["Content-Type": "application/json"],
                              body: Data(GatewayFixtures.previousMissing.utf8))
        }
        let client = GatewayClient(configuration: configuration, sessionConfiguration: session)
        await #expect(throws: GatewayError.previousResponseNotFound) {
            _ = try await client.stage(GatewayRequest(input: [], previousResponseID: "resp_doesnotexist"))
        }
    }

    @Test func reportsAStreamThatStopsBeforeCompletion() async {
        let truncated = GatewayFixtures.text.components(separatedBy: "event: response.completed").first!
        let (configuration, session) = GatewayStub.configuration { _, _, _ in
            GatewayStub.Reply(body: Data(truncated.utf8))
        }
        let client = GatewayClient(configuration: configuration, sessionConfiguration: session)
        await #expect(throws: GatewayError.streamEndedEarly) {
            _ = try await collect(client.stream(GatewayRequest(input: [])))
        }
    }

    @Test func reportsAGatewayThatIsDown() async {
        let (configuration, session) = GatewayStub.configuration { _, _, _ in
            GatewayStub.Reply(error: URLError(.cannotConnectToHost))
        }
        let client = GatewayClient(configuration: configuration, sessionConfiguration: session)
        await #expect(throws: GatewayError.self) {
            _ = try await collect(client.stream(GatewayRequest(input: [])))
        }
        do {
            _ = try await collect(client.stream(GatewayRequest(input: [])))
        } catch let error as GatewayError {
            guard case .unreachable = error else {
                Issue.record("expected unreachable, got \(error)")
                return
            }
        } catch {
            Issue.record("unexpected \(error)")
        }
    }

    @Test func retriesOnceWhenAKeptAliveConnectionWasDropped() async throws {
        let (configuration, session) = GatewayStub.configuration { _, _, attempt in
            attempt == 1
                ? GatewayStub.Reply(error: URLError(.networkConnectionLost))
                : GatewayStub.Reply(body: Data(GatewayFixtures.staged.utf8))
        }
        let client = GatewayClient(configuration: configuration, sessionConfiguration: session)
        let id = try await client.stage(GatewayRequest(input: []))
        #expect(id.hasPrefix("resp_"))
        #expect(GatewayStub.requests(for: configuration).count == 2)
    }

    @Test func refusesAModelThatIsNotOpenAIWithoutCallingTheNetwork() async {
        let (base, session) = GatewayStub.configuration { _, _, _ in GatewayStub.Reply() }
        var configuration = base
        configuration.model = "gemini/gemini-3-pro"
        let client = GatewayClient(configuration: configuration, sessionConfiguration: session)
        await #expect(throws: GatewayError.self) {
            _ = try await collect(client.stream(GatewayRequest(input: [])))
        }
        #expect(GatewayStub.requests(for: configuration).isEmpty)
    }

    @Test func listsModelsWithTheirInputs() async throws {
        let list = #"{"object":"list","data":[{"id":"codex/gpt-6.3-astra","modalities":{"input":["text","image","audio"]}},{"id":"codex/gpt-6.1-terra","modalities":{"input":["text","image"]}},{"id":"gemini/x","modalities":{"input":["text"]}}]}"#
        let (configuration, session) = GatewayStub.configuration { request, _, _ in
            #expect(request.httpMethod == "GET")
            #expect(request.url?.path == "/v1/models")
            return GatewayStub.Reply(headers: ["Content-Type": "application/json"], body: Data(list.utf8))
        }
        let client = GatewayClient(configuration: configuration, sessionConfiguration: session)
        let models = try await client.models()
        #expect(models.map(\.id) == ["codex/gpt-6.3-astra", "codex/gpt-6.1-terra"], "only OpenAI models are offered")
        #expect(models[0].acceptsAudio)
        #expect(!models[1].acceptsAudio)
    }

    @Test func stopsWhenTheListenerGoesAway() async throws {
        let (configuration, session) = GatewayStub.configuration { _, _, _ in
            GatewayStub.Reply(body: Data(GatewayFixtures.text.utf8))
        }
        let client = GatewayClient(configuration: configuration, sessionConfiguration: session)
        var seen = 0
        for try await event in client.stream(GatewayRequest(input: [])) {
            if case .textDelta = event { seen += 1 }
            if seen == 2 { break }
        }
        #expect(seen == 2)
    }
}
