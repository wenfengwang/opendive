import Foundation
import OpenDiveCore

enum TrialCase: String, CaseIterable {
    case introduction = "Write two short paragraphs introducing Open Skydive, an independent macOS desktop agent project. Return only the draft."
    case correction = "用一句简短的中文介绍 Open Skydive，说明它的目标是用语音控制 Mac。只输出这一句。"

    /// Structural checks only. Passing does not measure writing quality or factual accuracy.
    func accepts(_ draft: String) -> Bool {
        let text = draft.trimmingCharacters(in: .whitespacesAndNewlines)
        guard text.contains("Open Skydive") else { return false }
        switch self {
        case .introduction:
            let paragraphs = text.replacingOccurrences(of: "\r\n", with: "\n")
                .components(separatedBy: "\n\n")
            return paragraphs.count == 2 && paragraphs.allSatisfy {
                !$0.allSatisfy(\.isWhitespace) && $0.count <= 400
            }
        case .correction:
            return text.count <= 100 && text.contains("语音") && text.contains("Mac")
                && text.last == "。"
                && !text.dropLast().contains { $0.isNewline || "。！？.!?".contains($0) }
        }
    }
}

struct TrialResult {
    let step: TrialCase
    let firstUseful: Duration?
    let elapsed: Duration
    let completed: Bool
    let passed: Bool
}

enum Trial {
    static func run(with provider: any DraftModel) async -> [TrialResult] {
        let model = MeasuredModel(provider)
        let harness = DraftHarness(model: model)
        var results: [TrialResult] = []
        for step in TrialCase.allCases {
            guard !Task.isCancelled else { break }
            let start = ContinuousClock.now
            switch step {
            case .introduction: await harness.start(step.rawValue)
            case .correction: await harness.correct(step.rawValue)
            }
            for await state in await harness.updates() where state.phase != .running {
                let elapsed = start.duration(to: .now)
                let completed = state.phase == .completed
                let first = await model.firstUseful
                results.append(TrialResult(
                    step: step, firstUseful: first.map { start.duration(to: $0) },
                    elapsed: elapsed, completed: completed,
                    passed: completed && step.accepts(state.draft)
                ))
                break
            }
            guard results.last?.step == step, results.last?.passed == true else { break }
        }
        await harness.endSession()
        return results
    }
}

/// A correction initially shows the old draft. Measure incoming text before it reaches the view.
private actor MeasuredModel: DraftModel {
    private let provider: any DraftModel
    private(set) var firstUseful: ContinuousClock.Instant?

    init(_ provider: any DraftModel) {
        self.provider = provider
    }

    func generate(
        _ request: DraftRequest,
        emit: @escaping @Sendable (String) async -> Void
    ) async throws {
        firstUseful = nil
        let prompt = DraftRequest(instruction: request.instruction, draft: "")
        try await provider.generate(prompt) { chunk in
            if !chunk.allSatisfy(\.isWhitespace) { await self.markFirstText() }
            await emit(chunk)
        }
    }

    private func markFirstText() {
        if firstUseful == nil { firstUseful = .now }
    }
}
