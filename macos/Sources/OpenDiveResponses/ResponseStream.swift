import Foundation

struct Usage: Decodable, Sendable {
    let input_tokens: Int
    let output_tokens: Int
}

/// Both URLSession bytes and offline fixtures pass through this decoder.
/// Buffer only a single SSE event. A split UTF-8 code point stays intact until dispatch.
struct ResponseStream {
    enum Event {
        case delta(String)
        case completed(Usage?)
    }

    private struct Payload: Decodable {
        struct Response: Decodable {
            let status: String?
            let model: String?
            let usage: Usage?
        }
        let type: String
        let delta: String?
        let response: Response?
    }

    private let model: String
    private var total = 0
    private var line = Data()
    private var data = Data()
    private var lastWasCR = false
    private var hasText = false
    private var leadingSpace = ""

    init(model: String) {
        self.model = model
    }

    mutating func feed(_ byte: UInt8) throws -> Event? {
        total += 1
        guard total <= 2 * 1024 * 1024, data.count + line.count <= 256 * 1024 else {
            throw ResponsesError.invalidStream
        }
        let skipLF = lastWasCR && byte == 10
        lastWasCR = byte == 13
        if skipLF { return nil }
        if byte != 10 && byte != 13 {
            line.append(byte)
            return nil
        }
        if !line.isEmpty {
            defer { line.removeAll(keepingCapacity: true) }
            if line.starts(with: "data:".utf8) {
                var value = line.dropFirst(5)
                if value.first == 32 { value = value.dropFirst() }
                data.append(value)
                data.append(10)
            }
            return nil
        }
        guard !data.isEmpty else { return nil }
        defer { data.removeAll(keepingCapacity: true) }
        guard let payload = try? JSONDecoder().decode(Payload.self, from: data) else {
            throw ResponsesError.invalidStream
        }
        if let actual = payload.response?.model, actual != model && actual != Gateway.baseModel {
            throw ResponsesError.modelMismatch
        }
        switch payload.type {
        case "response.output_text.delta":
            guard let text = payload.delta else { throw ResponsesError.invalidStream }
            if text.isEmpty { return nil }
            if hasText { return .delta(text) }
            if text.allSatisfy(\.isWhitespace) {
                leadingSpace += text
                return nil
            }
            hasText = true
            return .delta(leadingSpace + text)
        case "response.completed":
            guard hasText, payload.response?.status == "completed" else {
                throw ResponsesError.invalidStream
            }
            return .completed(payload.response?.usage)
        case "error", "response.failed", "response.incomplete", "response.refusal.delta",
             "response.refusal.done":
            throw ResponsesError.rejected
        default:
            return nil
        }
    }
}
