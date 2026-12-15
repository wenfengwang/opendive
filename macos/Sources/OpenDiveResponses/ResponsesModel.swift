import Foundation
import OpenDiveCore

public enum ResponsesError: Error, Equatable {
    case configuration, denied, transport, invalidStream, modelMismatch, rejected
}

typealias TextSink = @Sendable (String) async -> Void

/// Each explicitly approved instruction may be sent once.
/// The caller obtains approval for the destination, model, prompts and cost first.
public actor ResponsesModel: DraftModel {
    private enum Source: Sendable {
        case gateway(Gateway)
        case fixtures([String: Data])
    }

    private let source: Source
    private var grants: Set<Data>
    private var running: [Data: Task<Usage?, Error>] = [:]
    private var counts: [Data: Usage] = [:]

    public init(endpoint: URL, model: String, approvedInstructions: [String]) throws {
        source = .gateway(try Gateway(endpoint: endpoint, model: model))
        grants = Set(approvedInstructions.map { Data($0.utf8) })
    }

    /// Each value contains a complete SSE body. This path never constructs a URLSession.
    public init(fixtures: [String: Data]) {
        source = .fixtures(fixtures)
        grants = Set(fixtures.keys.map { Data($0.utf8) })
    }

    public func usage(for instruction: String) -> (inputTokens: Int, outputTokens: Int)? {
        guard let usage = counts[Data(instruction.utf8)] else { return nil }
        return (usage.input_tokens, usage.output_tokens)
    }

    public func revoke() {
        grants.removeAll()
        for task in running.values { task.cancel() }
    }

    public func generate(
        _ request: DraftRequest,
        emit: @escaping @Sendable (String) async -> Void
    ) async throws {
        try Task.checkCancellation()
        let instruction = request.instruction
        guard instruction.utf8.count <= 4096, !instruction.allSatisfy(\.isWhitespace) else {
            throw ResponsesError.denied
        }
        // Byte equality avoids Swift String's equivalence of different Unicode encodings.
        let key = Data(instruction.utf8)
        guard grants.remove(key) != nil else { throw ResponsesError.denied }

        let work = Task<Usage?, Error>.detached { [source] in
            switch source {
            case .gateway(let gateway):
                return try await gateway.stream(instruction, emit: emit)
            case .fixtures(let fixtures):
                guard let bytes = fixtures[instruction] else { throw ResponsesError.denied }
                var parser = ResponseStream(model: Gateway.baseModel)
                for byte in bytes {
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
        running[key] = work
        defer { running[key] = nil }
        do {
            let usage = try await withTaskCancellationHandler {
                try await work.value
            } onCancel: {
                work.cancel()
            }
            guard !work.isCancelled, !Task.isCancelled else { throw CancellationError() }
            counts[key] = usage
        } catch {
            if work.isCancelled || Task.isCancelled { throw CancellationError() }
            // URL and payload diagnostics may include sensitive gateway details.
            throw error as? ResponsesError ?? .transport
        }
    }
}
