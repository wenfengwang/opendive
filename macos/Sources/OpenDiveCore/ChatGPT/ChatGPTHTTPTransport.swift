import Foundation

public struct ChatGPTHTTPRequest: Sendable {
    public let method: String
    public let url: URL
    public let headers: [String: String]
    public let body: Data?

    public init(method: String, url: URL, headers: [String: String] = [:], body: Data? = nil) {
        self.method = method
        self.url = url
        self.headers = headers
        self.body = body
    }
}

public struct ChatGPTHTTPResponse: Sendable {
    public let status: Int
    public let headers: [String: String]
    public let body: Data

    public init(status: Int, headers: [String: String] = [:], body: Data = Data()) {
        self.status = status
        self.headers = headers
        self.body = body
    }

    public func header(_ name: String) -> String? {
        headers.first { $0.key.caseInsensitiveCompare(name) == .orderedSame }?.value
    }
}

public protocol ChatGPTHTTPTransport: Sendable {
    func send(_ request: ChatGPTHTTPRequest) async throws -> ChatGPTHTTPResponse
}

public struct ChatGPTURLSessionTransport: ChatGPTHTTPTransport {
    public init() {}

    public func send(_ request: ChatGPTHTTPRequest) async throws -> ChatGPTHTTPResponse {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.timeoutIntervalForRequest = 45
        configuration.timeoutIntervalForResource = 60
        configuration.httpCookieStorage = nil
        configuration.urlCache = nil
        let session = URLSession(configuration: configuration)
        defer { session.finishTasksAndInvalidate() }
        var urlRequest = URLRequest(url: request.url)
        urlRequest.httpMethod = request.method
        urlRequest.httpBody = request.body
        for (name, value) in request.headers {
            urlRequest.setValue(value, forHTTPHeaderField: name)
        }
        let (data, response) = try await session.data(for: urlRequest)
        guard let http = response as? HTTPURLResponse else {
            throw ChatGPTAuthError(code: .network, message: "ChatGPT returned an invalid HTTP response.", retryable: true)
        }
        var headers: [String: String] = [:]
        for (key, value) in http.allHeaderFields {
            headers[String(describing: key)] = String(describing: value)
        }
        return ChatGPTHTTPResponse(status: http.statusCode, headers: headers, body: data)
    }
}

public enum ChatGPTBrowser {
    public static func openSystemBrowser(_ url: URL) async throws {
        let process = Process()
        process.executableURL = URL(fileURLWithPath: "/usr/bin/open")
        process.arguments = [url.absoluteString]
        do {
            try process.run()
        } catch {
            throw ChatGPTAuthError(code: .browserUnavailable, message: "The browser could not be opened. Check your default browser and try again.")
        }
        process.waitUntilExit()
        guard process.terminationStatus == 0 else {
            throw ChatGPTAuthError(code: .browserUnavailable, message: "The browser could not be opened. Check your default browser and try again.")
        }
    }
}
