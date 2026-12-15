import Foundation

/// How closely the model looks at an image. `auto` is the default for screen frames: in our
/// click test it hit every target within 1 px for about 1,000 more input tokens than `low`,
/// at the same latency (see `GatewayClient`).
public enum GatewayImageDetail: String, Sendable {
    case low, auto, high
}

/// One piece of a user message.
public enum GatewayContent: Equatable, Sendable {
    case text(String)
    /// A JPEG screen frame, sent as a data URL.
    case jpeg(Data, detail: GatewayImageDetail)
    /// A complete RIFF/WAVE file of mono 16-bit PCM (16 or 24 kHz both work), see `WAV.encode`.
    case wav(Data)
}

/// One input item of a Responses request.
public enum GatewayInputItem: Equatable, Sendable {
    case user([GatewayContent])
    case functionCallOutput(callID: String, output: String)
}

/// A Responses API function tool. `parameters` is a JSON Schema object, as JSON.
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

/// One `POST /v1/responses` request. Model, reasoning and tier come from `GatewayConfiguration`.
public struct GatewayRequest: Equatable, Sendable {
    public var input: [GatewayInputItem]
    /// Not inherited through `previous_response_id`, so it is sent with every request.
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

    public func httpBody(configuration: GatewayConfiguration) throws -> Data {
        try JSONSerialization.data(withJSONObject: jsonObject(configuration: configuration), options: [.withoutEscapingSlashes])
    }

    func jsonObject(configuration: GatewayConfiguration) throws -> [String: Any] {
        var body: [String: Any] = [
            "model": configuration.model,
            "stream": true,
            "store": true,
            "reasoning": ["effort": configuration.reasoningEffort],
            "input": input.map(\.jsonObject),
        ]
        if let tier = configuration.serviceTier { body["service_tier"] = tier }
        if let instructions { body["instructions"] = instructions }
        if let previousResponseID { body["previous_response_id"] = previousResponseID }
        if !generate { body["generate"] = false }
        if !tools.isEmpty { body["tools"] = try tools.map { try $0.jsonObject() } }
        return body
    }
}

extension GatewayInputItem {
    var jsonObject: [String: Any] {
        switch self {
        case .user(let content):
            return ["type": "message", "role": "user", "content": content.map(\.jsonObject)]
        case .functionCallOutput(let callID, let output):
            return ["type": "function_call_output", "call_id": callID, "output": output]
        }
    }
}

extension GatewayContent {
    var jsonObject: [String: Any] {
        switch self {
        case .text(let text):
            return ["type": "input_text", "text": text]
        case .jpeg(let jpeg, let detail):
            return [
                "type": "input_image",
                "image_url": "data:image/jpeg;base64,\(jpeg.base64EncodedString())",
                "detail": detail.rawValue,
            ]
        case .wav(let wav):
            return ["type": "input_audio", "input_audio": ["data": wav.base64EncodedString(), "format": "wav"]]
        }
    }
}

extension GatewayFunctionTool {
    func jsonObject() throws -> [String: Any] {
        guard let schema = try? JSONSerialization.jsonObject(with: parameters) as? [String: Any] else {
            throw GatewayError.configurationRejected("Tool \(name) needs a JSON Schema object as its parameters.")
        }
        var tool: [String: Any] = ["type": "function", "name": name, "description": description, "parameters": schema]
        if strict { tool["strict"] = true }
        return tool
    }
}
