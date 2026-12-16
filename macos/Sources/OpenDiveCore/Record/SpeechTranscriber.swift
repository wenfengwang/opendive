import Foundation

public struct SpeechTranscriptionError: LocalizedError, Equatable, Sendable {
    public let status: Int
    public let message: String

    public init(status: Int, message: String) {
        self.status = status
        self.message = message
    }

    public var errorDescription: String? { "Transcription failed (\(status)): \(message)" }
}

/// Turns recorded speech into text with OpenAI's transcription model.
public struct SpeechTranscriber: Sendable {
    public static let endpoint = URL(string: "https://api.openai.com/v1/audio/transcriptions")!
    public static let defaultModel = "gpt-4o-transcribe"

    private let transport: ChatGPTHTTPTransport
    private let model: String
    private let token: @Sendable () async throws -> String

    public init(
        transport: ChatGPTHTTPTransport,
        model: String = SpeechTranscriber.defaultModel,
        token: @escaping @Sendable () async throws -> String
    ) {
        self.transport = transport
        self.model = model
        self.token = token
    }

    public func transcribe(wav: Data) async throws -> String {
        let boundary = "opendive-" + UUID().uuidString
        let request = ChatGPTHTTPRequest(
            method: "POST",
            url: Self.endpoint,
            headers: [
                "Authorization": "Bearer \(try await token())",
                "Content-Type": "multipart/form-data; boundary=\(boundary)",
            ],
            body: Self.body(wav: wav, model: model, boundary: boundary)
        )
        let response = try await transport.send(request)
        let object = (try? JSONDecoder().decode(LiveJSON.self, from: response.body))?.objectValue
        guard (200..<300).contains(response.status) else {
            let message = object?["error"]?.objectValue?["message"]?.stringValue
            throw SpeechTranscriptionError(status: response.status, message: message ?? "No details from the service")
        }
        guard let text = object?["text"]?.stringValue else {
            throw SpeechTranscriptionError(status: response.status, message: "Unreadable response")
        }
        return text.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    private static func body(wav: Data, model: String, boundary: String) -> Data {
        var body = Data()
        func append(_ text: String) { body.append(Data(text.utf8)) }
        append("--\(boundary)\r\nContent-Disposition: form-data; name=\"model\"\r\n\r\n\(model)\r\n")
        append("--\(boundary)\r\nContent-Disposition: form-data; name=\"response_format\"\r\n\r\njson\r\n")
        append("--\(boundary)\r\nContent-Disposition: form-data; name=\"file\"; filename=\"speech.wav\"\r\nContent-Type: audio/wav\r\n\r\n")
        body.append(wav)
        append("\r\n--\(boundary)--\r\n")
        return body
    }
}
