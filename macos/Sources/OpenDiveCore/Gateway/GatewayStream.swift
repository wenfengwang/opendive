import Foundation

public struct GatewayFunctionCall: Equatable, Sendable {
    public var callID: String
    public var name: String
    /// The arguments as a JSON string, exactly as the model wrote them.
    public var arguments: String

    public init(callID: String, name: String, arguments: String) {
        self.callID = callID
        self.name = name
        self.arguments = arguments
    }
}

public struct GatewayUsage: Equatable, Sendable {
    public var inputTokens: Int
    public var cachedInputTokens: Int
    public var outputTokens: Int

    public init(inputTokens: Int, cachedInputTokens: Int, outputTokens: Int) {
        self.inputTokens = inputTokens
        self.cachedInputTokens = cachedInputTokens
        self.outputTokens = outputTokens
    }
}

public struct GatewayCompletion: Equatable, Sendable {
    /// Chain the next request on this with `previous_response_id`.
    public var responseID: String
    /// `completed`, or `incomplete` when the reply was cut short (e.g. an output limit).
    public var status: String
    public var usage: GatewayUsage?
    /// The tier the gateway says it used.
    public var serviceTier: String?

    public init(responseID: String, status: String, usage: GatewayUsage?, serviceTier: String?) {
        self.responseID = responseID
        self.status = status
        self.usage = usage
        self.serviceTier = serviceTier
    }
}

/// What a streamed response tells OpenDive. Failures are thrown as `GatewayError`.
public enum GatewayEvent: Equatable, Sendable {
    case created(responseID: String)
    case textDelta(String)
    case functionCall(GatewayFunctionCall)
    /// Always the last event of a successful stream.
    case completed(GatewayCompletion)
}

/// Splits a `text/event-stream` into event payloads, one byte at a time, so it works directly on
/// `URLSession.AsyncBytes` (whose `lines` view drops the blank lines that end events).
public struct ServerSentEventParser: Sendable {
    private var line: [UInt8] = []
    private var data: [String] = []

    public init() {}

    /// Feeds one byte; returns an event's data when the byte completes it.
    public mutating func push(_ byte: UInt8) -> String? {
        guard byte == UInt8(ascii: "\n") else {
            line.append(byte)
            return nil
        }
        return endLine()
    }

    /// Call at the end of the stream: returns the last event if it was not followed by a blank line.
    public mutating func finish() -> String? {
        if !line.isEmpty, let payload = endLine() { return payload }
        return dispatch()
    }

    private mutating func endLine() -> String? {
        if line.last == UInt8(ascii: "\r") { line.removeLast() }
        defer { line.removeAll(keepingCapacity: true) }
        if line.isEmpty { return dispatch() }
        let text = String(decoding: line, as: UTF8.self)
        if text.hasPrefix("data:") {
            var value = text.dropFirst(5)
            if value.first == " " { value = value.dropFirst() }
            data.append(String(value))
        }
        // `event:`, `id:`, `retry:` and `:` comments carry nothing OpenDive needs: the JSON has its own type.
        return nil
    }

    private mutating func dispatch() -> String? {
        guard !data.isEmpty else { return nil }
        defer { data.removeAll() }
        return data.joined(separator: "\n")
    }
}

/// Turns Responses streaming events into `GatewayEvent`s. Keeps a little state so a function
/// call reported both by `function_call_arguments.done` and `output_item.done` is emitted once.
public struct GatewayStreamDecoder: Sendable {
    private var calls: [String: (callID: String, name: String)] = [:]   // by item id
    private var emitted: Set<String> = []                               // call ids

    public init() {}

    /// Nil for events OpenDive does not need. Throws for failures and unreadable events.
    public mutating func decode(_ payload: Data) throws -> GatewayEvent? {
        guard let event = try? JSONSerialization.jsonObject(with: payload) as? [String: Any],
              let type = event["type"] as? String
        else { throw GatewayError.malformedEvent("not a JSON event") }
        let response = event["response"] as? [String: Any]

        switch type {
        case "response.created":
            guard let id = response?["id"] as? String else { throw GatewayError.malformedEvent(type) }
            return .created(responseID: id)

        case "response.output_text.delta":
            guard let delta = event["delta"] as? String else { throw GatewayError.malformedEvent(type) }
            return delta.isEmpty ? nil : .textDelta(delta)

        case "response.output_item.added":
            if let item = event["item"] as? [String: Any], item["type"] as? String == "function_call",
               let itemID = item["id"] as? String, let callID = item["call_id"] as? String, let name = item["name"] as? String {
                calls[itemID] = (callID, name)
            }
            return nil

        case "response.function_call_arguments.done":
            guard let itemID = event["item_id"] as? String, let call = calls[itemID] else { return nil }
            return emit(GatewayFunctionCall(callID: call.callID, name: call.name, arguments: event["arguments"] as? String ?? "{}"))

        case "response.output_item.done":
            guard let item = event["item"] as? [String: Any], item["type"] as? String == "function_call" else { return nil }
            guard let callID = item["call_id"] as? String, let name = item["name"] as? String else {
                throw GatewayError.malformedEvent(type)
            }
            return emit(GatewayFunctionCall(callID: callID, name: name, arguments: item["arguments"] as? String ?? "{}"))

        case "response.completed", "response.incomplete":
            guard let id = response?["id"] as? String else { throw GatewayError.malformedEvent(type) }
            let status = response?["status"] as? String ?? (type == "response.completed" ? "completed" : "incomplete")
            return .completed(GatewayCompletion(
                responseID: id,
                status: status,
                usage: Self.usage(response?["usage"] as? [String: Any]),
                serviceTier: response?["service_tier"] as? String
            ))

        case "response.failed":
            throw GatewayError(streamError: response?["error"] as? [String: Any])

        case "error":
            // Both shapes occur: `{"type":"error","error":{…}}` and `{"type":"error","code":…,"message":…}`.
            throw GatewayError(streamError: event["error"] as? [String: Any] ?? event)

        default:
            return nil
        }
    }

    private mutating func emit(_ call: GatewayFunctionCall) -> GatewayEvent? {
        guard emitted.insert(call.callID).inserted else { return nil }
        return .functionCall(call)
    }

    private static func usage(_ usage: [String: Any]?) -> GatewayUsage? {
        guard let usage, let input = usage["input_tokens"] as? Int, let output = usage["output_tokens"] as? Int else { return nil }
        let cached = (usage["input_tokens_details"] as? [String: Any])?["cached_tokens"] as? Int ?? 0
        return GatewayUsage(inputTokens: input, cachedInputTokens: cached, outputTokens: output)
    }
}
