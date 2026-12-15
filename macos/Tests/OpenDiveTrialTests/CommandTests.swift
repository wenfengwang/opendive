import Foundation
import Testing
@testable import OpenDiveTrial

@Suite(.timeLimit(.minutes(1)))
struct CommandTests {
    private let arguments = ["--live", "http://[::1]:1/v1/responses", "test/gpt-6.3-astra"]

    @Test @MainActor func offlineReplayRunsBothCasesWithoutPrintingOutputOrTiming() async {
        var messages: [String] = []
        let passed = await OpenDiveTrial.run(
            arguments: [],
            input: { Issue.record("Fixtures must never ask for consent."); return nil },
            output: { messages.append($0) }
        )
        #expect(passed)
        let text = messages.joined(separator: "\n")
        #expect(text.contains("Offline"))
        #expect(text.contains("Introduction PASS"))
        #expect(text.contains("Correction PASS"))
        #expect(!text.contains("ms"))
        #expect(!text.contains("Open Skydive"))
    }

    @Test func liveReportHasPerCaseDurationsAndOptionalUsage() {
        let result = TrialResult(
            step: .introduction, firstUseful: .milliseconds(23), elapsed: .milliseconds(65),
            completed: true, passed: true
        )
        let line = OpenDiveTrial.liveReport(result, usage: (inputTokens: 18, outputTokens: 12))
        #expect(line.contains("first useful 23.0 ms"))
        #expect(line.contains("elapsed 65.0 ms"))
        #expect(line.contains("tokens in 18 out 12"))
        #expect(!line.contains("Open Skydive"))
        let failed = TrialResult(step: .correction, firstUseful: nil, elapsed: .seconds(1), completed: false, passed: false)
        let failure = OpenDiveTrial.liveReport(failed, usage: nil)
        #expect(failure.contains("Correction FAIL"))
        #expect(failure.contains("first useful unavailable"))
        #expect(failure.contains("usage unavailable"))
    }

    @Test func declineOrEOFCannotPrepareLiveRun() {
        for reply in [nil, "", "yes", "SEND TWO extra"] {
            var messages: [String] = []
            let choice = OpenDiveTrial.prepare(arguments: arguments, input: {
                let preview = messages.joined(separator: "\n")
                for step in TrialCase.allCases { #expect(preview.contains(step.rawValue)) }
                for field in [
                    self.arguments[1], "gpt-6.3-astra", "2048", "max", "charges", "retention", "SEND TWO"
                ] {
                    #expect(preview.contains(field))
                }
                return reply
            }, output: { messages.append($0) })
            #expect(choice == nil)
            #expect(messages.last?.contains("No request") == true)
        }
    }

    @Test func exactConsentPreparesOnlyTheValidatedDestination() {
        let choice = OpenDiveTrial.prepare(arguments: arguments, input: { "SEND TWO" }, output: { _ in })
        guard case let .live(endpoint, model) = choice else {
            Issue.record("Expected a live plan without sending it.")
            return
        }
        #expect(endpoint.absoluteString == arguments[1])
        #expect(model == arguments[2])
    }

    @Test func invalidArgumentsCannotPromptOrEchoUntrustedText() {
        for invalid in [
            ["--live"], ["--other"],
            ["--live", "https://example.org/v1/responses", "gpt-6.3-astra"],
            ["--live", arguments[1] + "?hidden=value", arguments[2]],
            ["--live", arguments[1], "hidden"],
            arguments + ["hidden"]
        ] {
            let choice = OpenDiveTrial.prepare(arguments: invalid, input: {
                Issue.record("An invalid configuration must never ask for consent.")
                return nil
            }, output: { #expect(!$0.contains("hidden")) })
            #expect(choice == nil)
        }
    }
}
