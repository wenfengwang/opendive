import Foundation
import Testing
@testable import OpenDiveCore

@Suite("Gateway request")
struct GatewayRequestTests {
    let configuration = GatewayConfiguration()

    private func body(_ request: GatewayRequest, _ configuration: GatewayConfiguration? = nil) throws -> [String: Any] {
        let data = try request.httpBody(configuration: configuration ?? self.configuration)
        return try #require(try JSONSerialization.jsonObject(with: data) as? [String: Any])
    }

    @Test func defaultsPointAtTheLocalGatewayAndAstra() {
        #expect(configuration.baseURL.absoluteString == "http://127.0.0.1:3425/v1")
        #expect(configuration.model == "codex/gpt-6.3-astra")
        #expect(configuration.responsesURL.absoluteString == "http://127.0.0.1:3425/v1/responses")
        #expect(configuration.modelsURL.absoluteString == "http://127.0.0.1:3425/v1/models")
        #expect(configuration.apiKey == nil)
    }

    @Test func encodesTheStepShape() throws {
        let jpeg = Data([0xFF, 0xD8, 0xFF])
        let wav = WAV.encode(pcm16: Data(count: 4))
        let request = GatewayRequest(
            input: [.user([.text("Time: 1.0"), .jpeg(jpeg, detail: .auto), .wav(wav)])],
            instructions: "Be brief.",
            previousResponseID: "resp_1"
        )
        let json = try body(request)
        #expect(json["model"] as? String == "codex/gpt-6.3-astra")
        #expect(json["stream"] as? Bool == true)
        #expect(json["store"] as? Bool == true)
        #expect(json["instructions"] as? String == "Be brief.")
        #expect(json["previous_response_id"] as? String == "resp_1")
        #expect(json["service_tier"] as? String == "priority")
        #expect((json["reasoning"] as? [String: Any])?["effort"] as? String == "low")
        #expect(json["generate"] == nil, "generate is only sent when staging")
        #expect(json["tools"] == nil)

        let input = try #require(json["input"] as? [[String: Any]])
        #expect(input.count == 1)
        #expect(input[0]["type"] as? String == "message")
        #expect(input[0]["role"] as? String == "user")
        let content = try #require(input[0]["content"] as? [[String: Any]])
        #expect(content[0]["type"] as? String == "input_text")
        #expect(content[0]["text"] as? String == "Time: 1.0")
        #expect(content[1]["type"] as? String == "input_image")
        #expect(content[1]["image_url"] as? String == "data:image/jpeg;base64,\(jpeg.base64EncodedString())")
        #expect(content[1]["detail"] as? String == "auto")
        #expect(content[2]["type"] as? String == "input_audio")
        let audio = try #require(content[2]["input_audio"] as? [String: Any])
        #expect(audio["format"] as? String == "wav")
        #expect(audio["data"] as? String == wav.base64EncodedString())
    }

    @Test func stagingSendsGenerateFalse() throws {
        let json = try body(GatewayRequest(input: [.user([.text("frame")])], generate: false))
        #expect(json["generate"] as? Bool == false)
        #expect(json["previous_response_id"] == nil)
        #expect(json["instructions"] == nil)
    }

    @Test func encodesFunctionOutputsAndTools() throws {
        let tool = GatewayFunctionTool(
            name: "open_app",
            description: "Open an app",
            parameters: Data(#"{"type":"object","properties":{"name":{"type":"string"}},"required":["name"]}"#.utf8),
            strict: true
        )
        let request = GatewayRequest(input: [.functionCallOutput(callID: "call_1", output: "opened")], tools: [tool])
        let json = try body(request)
        let input = try #require(json["input"] as? [[String: Any]])
        #expect(input[0]["type"] as? String == "function_call_output")
        #expect(input[0]["call_id"] as? String == "call_1")
        #expect(input[0]["output"] as? String == "opened")
        let tools = try #require(json["tools"] as? [[String: Any]])
        #expect(tools[0]["type"] as? String == "function")
        #expect(tools[0]["name"] as? String == "open_app")
        #expect(tools[0]["description"] as? String == "Open an app")
        #expect(tools[0]["strict"] as? Bool == true)
        #expect((tools[0]["parameters"] as? [String: Any])?["type"] as? String == "object")
    }

    @Test func omitsServiceTierWhenNotSet() throws {
        var configuration = GatewayConfiguration()
        configuration.serviceTier = nil
        let json = try body(GatewayRequest(input: []), configuration)
        #expect(json["service_tier"] == nil)
    }

    @Test func rejectsAToolWhoseParametersAreNotAnObject() {
        let tool = GatewayFunctionTool(name: "x", description: "y", parameters: Data("[1]".utf8))
        #expect(throws: GatewayError.self) {
            try GatewayRequest(input: [], tools: [tool]).httpBody(configuration: configuration)
        }
    }

    // MARK: Configuration rules

    @Test func onlyAllowsOpenAIModelsThroughTheGateway() throws {
        try GatewayConfiguration().validate()
        try GatewayConfiguration(model: "codex/gpt-6.1-terra").validate()
        #expect(throws: GatewayError.self) { try GatewayConfiguration(model: "gemini/gemini-3-pro").validate() }
        #expect(throws: GatewayError.self) { try GatewayConfiguration(model: "gpt-6.3-astra").validate() }
    }

    @Test func refusesToTalkToProvidersDirectly() throws {
        for url in ["https://api.openai.com/v1", "https://generativelanguage.googleapis.com/v1", "ftp://127.0.0.1/v1"] {
            #expect(throws: GatewayError.self, "\(url)") {
                try GatewayConfiguration(baseURL: URL(string: url)!).validate()
            }
        }
        try GatewayConfiguration(baseURL: URL(string: "http://localhost:3425/v1")!).validate()
    }

    @Test func neverRevealsTheKey() {
        let configuration = GatewayConfiguration(apiKey: "sk-secret-value")
        #expect(!configuration.description.contains("sk-secret"))
        #expect(!String(reflecting: configuration).contains("sk-secret"))
        #expect(configuration.authorizationHeader == "Bearer sk-secret-value")
        #expect(GatewayConfiguration(apiKey: "  ").authorizationHeader == nil)
        #expect(GatewayConfiguration().authorizationHeader == nil)
    }
}
