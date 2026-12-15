import Foundation
import Network

/// An explicit loopback destination. A gateway may still forward the request off the Mac.
struct Gateway: Sendable {
    static let baseModel = "gpt-6.3-astra"
    let endpoint: URL
    let model: String

    init(endpoint: URL, model: String) throws {
        guard let scheme = endpoint.scheme, ["http", "https"].contains(scheme),
              let host = endpoint.host(percentEncoded: true),
              IPv4Address(host) == .loopback || host == "::1" || host == "[::1]",
              let port = endpoint.port, (1...65535).contains(port),
              endpoint.absoluteString == "\(scheme)://\(host == "::1" ? "[::1]" : host):\(port)/v1/responses",
              model.wholeMatch(of: /(?:[A-Za-z0-9_-]{1,32}\/)?gpt-6\.3-astra/) != nil
        else { throw ResponsesError.configuration }
        self.endpoint = endpoint
        self.model = model
    }

    func request(for instruction: String) throws -> URLRequest {
        var request = URLRequest(url: endpoint)
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.setValue("text/event-stream", forHTTPHeaderField: "Accept")
        request.httpBody = try JSONSerialization.data(withJSONObject: [
            "model": model, "input": instruction, "stream": true, "store": false,
            "reasoning": ["effort": "max"], "max_output_tokens": 2048,
        ])
        return request
    }

    static func check(_ response: URLResponse) throws {
        guard let http = response as? HTTPURLResponse, http.statusCode == 200,
              http.mimeType == "text/event-stream"
        else { throw ResponsesError.transport }
    }

    func stream(
        _ instruction: String, using config: URLSessionConfiguration = .ephemeral,
        emit: @escaping TextSink
    ) async throws -> Usage? {
        config.urlCache = nil
        config.httpCookieStorage = nil
        config.httpShouldSetCookies = false
        config.urlCredentialStorage = nil
        config.timeoutIntervalForRequest = 60
        config.timeoutIntervalForResource = 120
        let session = URLSession(configuration: config, delegate: NoRedirect(), delegateQueue: nil)
        defer { session.invalidateAndCancel() }
        return try await withTaskCancellationHandler {
            try await receive(instruction, session: session, emit: emit)
        } onCancel: {
            // Also close a connection stalled between events.
            session.invalidateAndCancel()
        }
    }

    private func receive(
        _ instruction: String, session: URLSession, emit: @escaping TextSink
    ) async throws -> Usage? {
        try Task.checkCancellation()
        let (bytes, response) = try await session.bytes(for: request(for: instruction))
        defer { bytes.task.cancel() }
        try Self.check(response)
        var parser = ResponseStream(model: model)
        for try await byte in bytes {
            try Task.checkCancellation()
            if let event = try parser.feed(byte) {
                switch event {
                case .delta(let text): await emit(text)
                case .completed(let usage): return usage
                }
            }
        }
        throw ResponsesError.invalidStream
    }
}

private final class NoRedirect: NSObject, URLSessionTaskDelegate {
    func urlSession(
        _ session: URLSession, task: URLSessionTask,
        willPerformHTTPRedirection response: HTTPURLResponse, newRequest request: URLRequest
    ) async -> URLRequest? {
        nil
    }
}
