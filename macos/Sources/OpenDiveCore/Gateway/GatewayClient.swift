import Foundation

/*
 Gateway notes — verified live against Magpie at http://127.0.0.1:3425/v1 with codex/gpt-6.3-astra
 on December 15, 2026 (Apple M1 Pro). No key was required that day; a bogus bearer was ignored.

 Request: POST /v1/responses, Content-Type: application/json, Accept: text/event-stream,
          optional Authorization: Bearer <key>
   {"model":"codex/gpt-6.3-astra","stream":true,"store":true,"reasoning":{"effort":"low"},
    "service_tier":"priority","instructions":"…","previous_response_id":"resp_…",
    "input":[{"type":"message","role":"user","content":[
        {"type":"input_text","text":"Time: …"},
        {"type":"input_image","image_url":"data:image/jpeg;base64,…","detail":"auto"},
        {"type":"input_audio","input_audio":{"data":"<base64 WAV>","format":"wav"}}]},
      {"type":"function_call_output","call_id":"call_…","output":"…"}],
    "tools":[{"type":"function","name":"…","description":"…","parameters":{…},"strict":true}]}
   Staging adds "generate":false. The step protocol sends no tools: commands and speech arrive as
   output_text lines. Tools and function_call_output stay supported and verified for other callers.
   Audio: WAV, mono PCM16, 16 kHz and 24 kHz both transcribed correctly (English and Mandarin).
     A bare string "format" is rejected ("Audio format must be an object") unless nested in
     input_audio as above; {"type":"audio/pcm","rate":16000} with raw PCM is rejected
     (invalid_audio_data). `audio_url` data URLs also work; we use the nested form.
   `instructions` is not inherited through previous_response_id, so every request repeats it.
   `service_tier:"priority"` is accepted; the response reports "default".

 Stream: SSE, one JSON object per `data:` line, `event:` lines repeat the type.
   response.created {response:{id}} → response.in_progress → response.output_item.added →
   response.content_part.added → response.output_text.delta {delta}… → response.output_text.done →
   response.content_part.done → response.output_item.done → response.completed
   {response:{id,status,service_tier,usage:{input_tokens,input_tokens_details:{cached_tokens},output_tokens}}}
   Function calls: output_item.added {item:{type:"function_call",id,call_id,name}} →
   function_call_arguments.delta… → function_call_arguments.done {item_id,arguments} →
   output_item.done {item:{type:"function_call",call_id,name,arguments}}.
   A staged request (generate:false) streams only created → in_progress → completed, no output.
 Errors: HTTP 400 {"error":{"code":"previous_response_not_found"|"invalid_audio_data"|"model_not_found",
   "message","type":"invalid_request_error"}}; in-stream `error` / `response.failed`.

 Staging and transport. Both HTTP and the Responses WebSocket (HTTP 101 at /v1/responses) accept
 generate:false, but differently:
   - WebSocket: acknowledged in ~5 ms with zero tokens: the gateway only buffers the items. The ids
     (resp_18f…) live on that socket: HTTP and other sockets get previous_response_not_found.
     `response.cancel` is rejected (unsupported_message), so cancelling means closing the socket,
     which loses the staged items. No latency gain measured (final TTFT 1,993 vs 1,885 ms unstaged).
   - HTTP: the stage is a real upstream request (~0.4–1.4 s, billed for the whole chain with
     cached_tokens 0) and its id works on any connection. It does not warm the prompt cache: with
     unique content the final request showed only the gateway prefix cached. It still shortens the
     final request: 6.5 s clip + 1280 px frame, unique content, 6 pairs: final TTFT median 1,986 ms
     staged vs 2,210 ms unstaged (staged faster in 6 of 6); an earlier 8-pair run on a warm chain
     gave 1,615 vs 1,801 ms (7 of 8).
 So OpenDive uses HTTP only: one transport, ids that survive reconnects, and cancellation by
 cancelling the request (the stream ends on our side at once, measured 0 ms; the chain carries on
 from the last finished response). Each stage costs a full prompt. The app sends one complete
 utterance with the current frame and keeps idle samples local.

 Measured time to first text delta / to completion, Swift client, Persona instructions, unique
 content per trial, medians of n=5 (`GatewayLiveTests.benchmark`, December 15, 2026):
   text only (header)                  1,671 / 1,804 ms
   audio EN (2.9 s clip)               1,961 / 2,028 ms
   audio ZH (1.9 s clip)               1,690 / 1,861 ms
   audio EN + 1280 px frame, low       1,920 / 1,977 ms   (+212 tokens per frame)
   audio EN + 1280 px frame, auto      1,990 / 2,172 ms   (+1,249 tokens per frame)
   audio ZH + 1280 px frame, auto      1,782 / 1,945 ms
   stage (frame + audio, generate:false) acknowledged after 976 ms
   staged final ("stopped speaking")   1,844 / 1,870 ms   (vs 1,990 unstaged)
 Earlier runs agree: staged faster in 6 of 6 unique-content pairs (1,986 vs 2,210 ms) and 7 of 8 on
 a warm chain; priority tier 1,233 vs 1,598 ms text-only first delta (n=6 each).
 Click accuracy on a 1280×832 frame with 24 labels, 6 targets: low missed one by 11 px,
 auto and high were within 2 px on all; hence `auto` for frames despite ~70 ms.
 Step protocol, verified with Persona: "open Notes" by voice (EN and ZH) → `open "Notes"` first,
 then one spoken line in the user's language; "send this email" on a mail draft → only
 "Send it to Anna now?"; after "yes" → `confirm 3000 899 100` on the Send button (centre 898, 100).
 Cancelling a reply ends its stream in < 1 ms; the chain continues from the last finished response.
 The gateway adds a ~3,450-token system prefix to every request; it is cached (cached_tokens).
 Live tests: OPENDIVE_LIVE_TESTS=1 swift test --filter GatewayLive (add OPENDIVE_LIVE_BENCHMARK=1
 for the table above).
*/

/// Something that can run Responses requests: the real client, or a fake in tests.
public protocol GatewayResponding: Sendable {
    /// Streams one generating request. Ends after `.completed`; throws `GatewayError` on failure.
    /// Stop iterating (or cancel the iterating task) to cancel the request.
    func stream(_ request: GatewayRequest) -> AsyncThrowingStream<GatewayEvent, Error>
    /// Adds the input to the chain without a reply (`generate: false`) and returns the id to chain on.
    func stage(_ request: GatewayRequest) async throws -> String
}

/// A model the gateway offers.
public struct GatewayModel: Equatable, Sendable {
    public var id: String
    public var inputModalities: [String]

    public var acceptsAudio: Bool { inputModalities.contains("audio") }
}

/// The Responses API over HTTP streaming, through the local gateway.
public final class GatewayClient: GatewayResponding {
    public let configuration: GatewayConfiguration
    private let session: URLSession
    private static let maxErrorBody = 64 * 1024

    public init(configuration: GatewayConfiguration, sessionConfiguration: URLSessionConfiguration = .ephemeral) {
        self.configuration = configuration
        let settings = (sessionConfiguration.copy() as? URLSessionConfiguration) ?? .ephemeral
        settings.timeoutIntervalForRequest = configuration.idleTimeout
        settings.timeoutIntervalForResource = 600
        settings.waitsForConnectivity = false
        settings.requestCachePolicy = .reloadIgnoringLocalCacheData
        settings.urlCache = nil
        settings.httpCookieStorage = nil
        session = URLSession(configuration: settings, delegate: GatewayRedirectPolicy(), delegateQueue: nil)
    }

    deinit {
        session.invalidateAndCancel()
    }

    /// Cancels every request in flight. The client cannot be used afterwards.
    public func invalidate() {
        session.invalidateAndCancel()
    }

    public func stream(_ request: GatewayRequest) -> AsyncThrowingStream<GatewayEvent, Error> {
        let (stream, continuation) = AsyncThrowingStream.makeStream(of: GatewayEvent.self)
        let task = Task { [session, configuration] in
            do {
                try await Self.run(request, configuration: configuration, session: session) { continuation.yield($0) }
                continuation.finish()
            } catch is CancellationError {
                continuation.finish()
            } catch {
                continuation.finish(throwing: error)
            }
        }
        continuation.onTermination = { _ in task.cancel() }
        return stream
    }

    public func stage(_ request: GatewayRequest) async throws -> String {
        var staged = request
        staged.generate = false
        for try await event in stream(staged) {
            if case .completed(let completion) = event { return completion.responseID }
        }
        try Task.checkCancellation()
        throw GatewayError.streamEndedEarly
    }

    /// The OpenAI models the gateway offers. Also a cheap reachability and key check, and it opens
    /// the connection ahead of the first request.
    public func models() async throws -> [GatewayModel] {
        try configuration.validate()
        let request = urlRequest(url: configuration.modelsURL, method: "GET", accept: "application/json")
        let (data, response) = try await Self.mapped { try await self.session.data(for: request) }
        let status = (response as? HTTPURLResponse)?.statusCode ?? 0
        guard status == 200 else {
            throw GatewayError(status: status, body: data, retryAfter: Self.retryAfter(response))
        }
        guard let list = (try? JSONSerialization.jsonObject(with: data) as? [String: Any])?["data"] as? [[String: Any]] else {
            throw GatewayError.malformedEvent("model list")
        }
        return list.compactMap { entry in
            guard let id = entry["id"] as? String, id.hasPrefix(GatewayConfiguration.openAIModelPrefix) else { return nil }
            let inputs = (entry["modalities"] as? [String: Any])?["input"] as? [String] ?? []
            return GatewayModel(id: id, inputModalities: inputs)
        }
    }

    // MARK: Private

    private func urlRequest(url: URL, method: String, accept: String) -> URLRequest {
        var request = URLRequest(url: url)
        request.httpMethod = method
        request.setValue(accept, forHTTPHeaderField: "Accept")
        if let authorization = configuration.authorizationHeader {
            request.setValue(authorization, forHTTPHeaderField: "Authorization")
        }
        return request
    }

    private static func run(
        _ request: GatewayRequest,
        configuration: GatewayConfiguration,
        session: URLSession,
        yield: (GatewayEvent) -> Void
    ) async throws {
        try configuration.validate()
        var urlRequest = URLRequest(url: configuration.responsesURL)
        urlRequest.httpMethod = "POST"
        urlRequest.setValue("application/json", forHTTPHeaderField: "Content-Type")
        urlRequest.setValue("text/event-stream", forHTTPHeaderField: "Accept")
        if let authorization = configuration.authorizationHeader {
            urlRequest.setValue(authorization, forHTTPHeaderField: "Authorization")
        }
        urlRequest.httpBody = try request.httpBody(configuration: configuration)

        try await mapped {
            let (bytes, response) = try await open(urlRequest, session: session)
            let status = (response as? HTTPURLResponse)?.statusCode ?? 0
            guard status == 200 else {
                var body = Data()
                for try await byte in bytes {
                    body.append(byte)
                    if body.count >= maxErrorBody { break }
                }
                throw GatewayError(status: status, body: body, retryAfter: retryAfter(response))
            }

            var parser = ServerSentEventParser()
            var decoder = GatewayStreamDecoder()
            func handle(_ payload: String) throws -> Bool {
                guard payload != "[DONE]", let event = try decoder.decode(Data(payload.utf8)) else { return false }
                yield(event)
                if case .completed = event { return true }
                return false
            }
            for try await byte in bytes {
                if let payload = parser.push(byte), try handle(payload) { return }
            }
            if let payload = parser.finish(), try handle(payload) { return }
            try Task.checkCancellation()
            throw GatewayError.streamEndedEarly
        }
    }

    /// Opens the request, retrying once when a kept-alive connection turned out to be dead.
    private static func open(_ request: URLRequest, session: URLSession) async throws -> (URLSession.AsyncBytes, URLResponse) {
        do {
            return try await session.bytes(for: request)
        } catch let error as URLError where error.code == .networkConnectionLost {
            try Task.checkCancellation()
            return try await session.bytes(for: request)
        }
    }

    /// Runs `body`, turning `URLSession` failures into `GatewayError` or `CancellationError`.
    private static func mapped<T>(_ body: () async throws -> T) async throws -> T {
        do {
            return try await body()
        } catch let error as URLError {
            if error.code == .cancelled || Task.isCancelled { throw CancellationError() }
            throw GatewayError(error)
        }
    }

    private static func retryAfter(_ response: URLResponse) -> TimeInterval? {
        ((response as? HTTPURLResponse)?.value(forHTTPHeaderField: "Retry-After")).flatMap(TimeInterval.init)
    }
}


final class GatewayRedirectPolicy: NSObject, URLSessionTaskDelegate {
    func urlSession(_ session: URLSession, task: URLSessionTask,
                    willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest) async -> URLRequest? {
        nil
    }
}
