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
    /// The tier the service says it used.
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
