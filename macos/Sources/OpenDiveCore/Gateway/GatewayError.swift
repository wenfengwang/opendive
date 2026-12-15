import Foundation

/// Everything that can go wrong in a session with the model. Descriptions never contain credentials,
/// the request or the reply; they are safe to log.
public enum GatewayError: Error, Equatable, Sendable {
    /// The session configuration is invalid or unsupported.
    case configurationRejected(String)
    /// Nothing answered: the service is not running, the network is down, or the connection broke.
    case unreachable(String)
    /// The service wants a key, or rejected the saved credentials.
    case unauthorized(status: Int)
    case rateLimited(retryAfter: TimeInterval?)
    /// The chain this request continues is gone (e.g. the service restarted); start a new one.
    case previousResponseNotFound
    /// The service refused this request (4xx). Retrying it unchanged will fail again.
    case rejected(status: Int, code: String?, message: String)
    /// The service or the model failed (5xx, `response.failed`, an `error` event).
    case server(status: Int?, code: String?, message: String)
    case timedOut
    /// The stream closed before `response.completed`.
    case streamEndedEarly
    /// The service sent something that is not a session event.
    case malformedEvent(String)

    /// Worth trying again after a moment, unchanged.
    public var isTransient: Bool {
        switch self {
        case .unreachable, .rateLimited, .server, .timedOut, .streamEndedEarly:
            return true
        case .configurationRejected, .unauthorized, .previousResponseNotFound, .rejected, .malformedEvent:
            return false
        }
    }

    /// Maps a non-200 HTTP reply. The body is the service's `{"error":{code,message}}` when it has one.
    init(status: Int, body: Data, retryAfter: TimeInterval? = nil) {
        let error = (try? JSONSerialization.jsonObject(with: body) as? [String: Any])?["error"] as? [String: Any]
        let code = error?["code"] as? String
        let message = (error?["message"] as? String)
            ?? String(decoding: body.prefix(300), as: UTF8.self).trimmingCharacters(in: .whitespacesAndNewlines)
        switch status {
        case 401, 403:
            self = .unauthorized(status: status)
        case 429:
            self = .rateLimited(retryAfter: retryAfter)
        case _ where code == "previous_response_not_found":
            self = .previousResponseNotFound
        case 400..<500:
            self = .rejected(status: status, code: code, message: message)
        default:
            self = .server(status: status, code: code, message: message)
        }
    }

    /// Maps the `error` object of an `error` event or a failed response.
    init(streamError error: [String: Any]?) {
        let code = error?["code"] as? String
        let message = error?["message"] as? String ?? "The model stopped with an error."
        if code == "previous_response_not_found" {
            self = .previousResponseNotFound
        } else if code == "invalid_api_key" || code == "unauthorized" {
            self = .unauthorized(status: 401)
        } else {
            self = .server(status: nil, code: code, message: message)
        }
    }

    /// Maps a transport failure from `URLSession`.
    init(_ error: URLError) {
        switch error.code {
        case .timedOut:
            self = .timedOut
        case .userAuthenticationRequired:
            self = .unauthorized(status: 401)
        default:
            self = .unreachable(error.localizedDescription)
        }
    }
}

extension GatewayError: CustomStringConvertible, LocalizedError {
    public var description: String {
        switch self {
        case .configurationRejected(let reason): return reason
        case .unreachable(let reason): return "The session service could not be reached: \(reason)"
        case .unauthorized(let status): return "The session service rejected the sign-in (HTTP \(status))."
        case .rateLimited: return "The session service is rate limiting requests."
        case .previousResponseNotFound: return "The session service no longer has the conversation."
        case .rejected(let status, _, _): return "The session service refused the request (HTTP \(status))."
        case .server: return "The model could not complete the request. Please try again."
        case .timedOut: return "The session service took too long to answer."
        case .streamEndedEarly: return "The reply stopped before it was complete."
        case .malformedEvent: return "The session service sent an unreadable event."
        }
    }

    public var errorDescription: String? { description }
}
