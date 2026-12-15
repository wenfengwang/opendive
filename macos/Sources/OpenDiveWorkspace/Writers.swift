import Foundation
import FoundationModels
import OpenDiveCore

private enum WritingError: Error { case empty, unavailable, unexpectedRevision }

/// Local commands are literal text operations. No model or network is involved.
struct TextTools: DraftModel {
    static func transform(_ request: DraftRequest) throws -> String {
        let input = request.instruction.trimmingCharacters(in: .whitespacesAndNewlines)
        let parts = input.split(maxSplits: 1, omittingEmptySubsequences: false) { ":：".contains($0) }
        let command = parts[0].trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        let body = parts.count == 2
            ? parts[1].trimmingCharacters(in: .whitespacesAndNewlines) : request.draft
        let lines = body.split(whereSeparator: \.isNewline)
            .map { $0.trimmingCharacters(in: .whitespaces) }
            .filter { !$0.isEmpty }

        let result: String
        switch command {
        case "write", "写", "写入": result = parts.count == 2 ? body : ""
        case "bullets", "列表": result = lines.map { "• \($0)" }.joined(separator: "\n")
        case "sort", "排序": result = lines.sorted().joined(separator: "\n")
        case "deduplicate", "去重":
            var seen = Set<String>()
            result = lines.filter { seen.insert($0).inserted }.joined(separator: "\n")
        case "shorten", "缩短", "改成一句":
            if let end = body.firstIndex(where: { ".!?。！？\n".contains($0) }) {
                result = String(body[...end]).trimmingCharacters(in: .whitespacesAndNewlines)
            } else {
                result = body
            }
        default: result = input
        }
        guard !result.isEmpty else { throw WritingError.empty }
        return result
    }

    func generate(
        _ request: DraftRequest, emit: @escaping @Sendable (String) async -> Void
    ) async throws {
        let result = try Self.transform(request)
        let size = (result.count + 119) / 120
        var remaining = result[...]
        while !remaining.isEmpty {
            try Task.checkCancellation()
            await emit(String(remaining.prefix(size)))
            remaining = remaining.dropFirst(size)
            if !remaining.isEmpty { try await Task.sleep(for: .milliseconds(30)) }
        }
    }
}

struct DeviceWriter: DraftModel {
    func generate(
        _ request: DraftRequest, emit: @escaping @Sendable (String) async -> Void
    ) async throws {
        guard SystemLanguageModel.default.isAvailable else { throw WritingError.unavailable }
        let session = LanguageModelSession(
            model: SystemLanguageModel.default,
            instructions: "Write the requested draft. Return only the draft text in the requested language."
        )
        let prompt = request.draft.isEmpty ? request.instruction :
            "Current draft:\n\(request.draft)\n\nRequested change:\n\(request.instruction)"
        var previous = ""
        for try await snapshot in session.streamResponse(to: prompt) {
            try Task.checkCancellation()
            // Foundation Models delivers cumulative text. DraftModel emits only new text.
            guard snapshot.content.hasPrefix(previous) else { throw WritingError.unexpectedRevision }
            let suffix = snapshot.content.dropFirst(previous.count)
            if !suffix.isEmpty { await emit(String(suffix)) }
            previous = snapshot.content
        }
    }
}
