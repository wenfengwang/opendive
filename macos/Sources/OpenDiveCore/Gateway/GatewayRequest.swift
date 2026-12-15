import Foundation

/// How closely the model looks at an image. Screen frames use `auto`.
public enum GatewayImageDetail: String, Sendable {
    case low, auto, high
}

/// One piece of a user message.
public enum GatewayContent: Equatable, Sendable {
    case text(String)
    /// A JPEG screen frame.
    case jpeg(Data, detail: GatewayImageDetail)
    /// A complete RIFF/WAVE file of mono 16-bit PCM, see `WAV.encode`.
    case wav(Data)
}

/// One input item of a session request.
public enum GatewayInputItem: Equatable, Sendable {
    case user([GatewayContent])
    case functionCallOutput(callID: String, output: String)
}

/// A function tool the model may call. `parameters` is a JSON Schema object, as JSON.
public struct GatewayFunctionTool: Equatable, Sendable {
    public var name: String
    public var description: String
    public var parameters: Data
    public var strict: Bool

    public init(name: String, description: String, parameters: Data, strict: Bool = false) {
        self.name = name
        self.description = description
        self.parameters = parameters
        self.strict = strict
    }
}

/// One model request: user input, instructions, the chain head and any tools.
public struct GatewayRequest: Equatable, Sendable {
    public var input: [GatewayInputItem]
    /// Sent with every request because a stored chain does not carry instructions.
    public var instructions: String?
    public var previousResponseID: String?
    /// False stages the input in the chain without generating a reply.
    public var generate: Bool
    public var tools: [GatewayFunctionTool]

    public init(
        input: [GatewayInputItem],
        instructions: String? = nil,
        previousResponseID: String? = nil,
        generate: Bool = true,
        tools: [GatewayFunctionTool] = []
    ) {
        self.input = input
        self.instructions = instructions
        self.previousResponseID = previousResponseID
        self.generate = generate
        self.tools = tools
    }
}
