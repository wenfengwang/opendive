import Foundation
import OpenDiveCore
import Testing
@testable import OpenDiveTrial

private actor Writer: DraftModel {
    var requests: [DraftRequest] = []
    let replies: [[String]]
    let fail: Bool

    init(_ replies: [[String]], fail: Bool = false) {
        self.replies = replies
        self.fail = fail
    }

    func generate(
        _ request: DraftRequest,
        emit: @escaping @Sendable (String) async -> Void
    ) async throws {
        requests.append(request)
        guard let reply = replies.dropFirst(requests.count - 1).first else {
            throw CancellationError()
        }
        for delta in reply { await emit(delta) }
        if fail { throw CancellationError() }
    }
}

@Suite(.timeLimit(.minutes(1)))
struct TrialTests {
    private let introduction = "Open Skydive is an independent project.\n\nIt explores voice control for macOS."
    private let correction = "Open Skydive 的目标是让你用语音控制 Mac。"

    @Test func runsOnlyTheTwoFixedPromptsWithoutSendingDrafts() async throws {
        let model = Writer([["  ", introduction], [correction]])
        let results = await Trial.run(with: model)
        #expect(await model.requests == [
            DraftRequest(
                instruction: "Write two short paragraphs introducing Open Skydive, an independent macOS desktop agent project. Return only the draft.",
                draft: ""
            ),
            DraftRequest(instruction: "用一句简短的中文介绍 Open Skydive，说明它的目标是用语音控制 Mac。只输出这一句。", draft: "")
        ])
        #expect(results.map(\.passed) == [true, true])
        for result in results {
            let first = try #require(result.firstUseful)
            #expect(first >= .zero)
            #expect(first <= result.elapsed)
        }
    }

    @Test func ignoresWhitespaceAndNeverCountsThePreviousDraftAsNewText() async throws {
        let model = Writer([[introduction], [" \t", "\n"]])
        let results = await Trial.run(with: model)
        #expect(results.map(\.passed) == [true, false])
        let last = try #require(results.last)
        #expect(last.firstUseful == nil)
    }

    @Test func failedStreamWithValidPartialOutputStopsBeforeCorrection() async {
        let model = Writer([[introduction]], fail: true)
        let results = await Trial.run(with: model)
        #expect(results.map(\.passed) == [false])
        #expect(await model.requests.count == 1)
    }

    @Test func wrongShapeStopsBeforeCorrection() async {
        let model = Writer([["One paragraph about Open Skydive."]])
        let results = await Trial.run(with: model)
        #expect(results.map(\.passed) == [false])
        #expect(await model.requests.count == 1)
    }

    @Test func rejectsAdditionalSentencesOrMissingSubject() {
        #expect(!TrialCase.correction.accepts(correction + "第二句。"))
        #expect(!TrialCase.correction.accepts("Open Skydive\r\n支持语音控制 Mac。"))
        #expect(!TrialCase.correction.accepts("用语音控制 Mac。"))
        #expect(!TrialCase.correction.accepts("Open Skydive controls your Mac by voice."))
        #expect(TrialCase.introduction.accepts(introduction.replacingOccurrences(of: "\n", with: "\r\n")))
        #expect(!TrialCase.introduction.accepts(introduction + "\n\nThird paragraph."))
    }
}
