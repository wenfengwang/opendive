import Foundation
import OpenDiveResponses

@main
enum OpenDiveTrial {
    enum Plan {
        case offline
        case live(URL, String)
    }

    static func main() async {
        let passed = await run(
            arguments: Array(CommandLine.arguments.dropFirst()),
            input: { readLine() },
            output: { FileHandle.standardOutput.write(Data(($0 + "\n").utf8)) }
        )
        if !passed { exit(EXIT_FAILURE) }
    }

    static func prepare(
        arguments: [String], input: () -> String?, output: (String) -> Void
    ) -> Plan? {
        if arguments.isEmpty { return .offline }
        guard arguments.count == 3, arguments[0] == "--live",
              let endpoint = URL(string: arguments[1], encodingInvalidCharacters: false),
              (try? ResponsesModel(endpoint: endpoint, model: arguments[2], approvedInstructions: [])) != nil
        else {
            output("Usage: OpenDiveTrial [--live <loopback URL ending in /v1/responses> <model>]")
            return nil
        }
        output("""
            Live OpenAI trial via \(endpoint.absoluteString)
            Model gpt-6.3-astra with max reasoning. Any gateway prefix is hidden.
            Up to two requests with 2048 output tokens each. Usage limits and charges may apply.
            The gateway can forward both prompts to OpenAI. Provider and gateway retention are unknown.
            The two fixed prompts are the only input. Previous drafts and desktop content are excluded.
            1. \(TrialCase.introduction.rawValue)
            2. \(TrialCase.correction.rawValue)
            Type SEND TWO to approve this run. Anything else cancels.
            """)
        guard input() == "SEND TWO" else {
            output("Cancelled. No request sent.")
            return nil
        }
        return .live(endpoint, arguments[2])
    }

    @MainActor
    static func run(
        arguments: [String], input: () -> String?, output: (String) -> Void
    ) async -> Bool {
        guard let plan = prepare(arguments: arguments, input: input, output: output) else { return false }
        let model: ResponsesModel
        switch plan {
        case .offline:
            output("Offline SSE replay. Structural checks only. No live model or inference timing.")
            model = ResponsesModel(fixtures: fixtures)
        case let .live(endpoint, name):
            do {
                model = try ResponsesModel(
                    endpoint: endpoint, model: name,
                    approvedInstructions: TrialCase.allCases.map(\.rawValue)
                )
            } catch {
                output("Invalid model configuration. No request sent.")
                return false
            }
            output("Live trial. Structural checks only.")
        }

        let results = await Trial.run(with: model)
        for result in results {
            switch plan {
            case .offline:
                output(status(result))
            case .live:
                let counts = await model.usage(for: result.step.rawValue)
                output(liveReport(result, usage: counts))
            }
        }
        await model.revoke()
        return results.count == TrialCase.allCases.count && results.allSatisfy(\.passed)
    }

    private static func status(_ result: TrialResult) -> String {
        let label = result.step == .introduction ? "Introduction" : "Correction"
        if !result.completed { return label + " FAIL (incomplete stream)" }
        return label + (result.passed ? " PASS" : " FAIL")
    }

    static func liveReport(
        _ result: TrialResult, usage: (inputTokens: Int, outputTokens: Int)?
    ) -> String {
        let first = result.firstUseful.map(milliseconds) ?? "unavailable"
        let counts = usage.map { "tokens in \($0.inputTokens) out \($0.outputTokens)" } ?? "usage unavailable"
        return "\(status(result)) | first useful \(first) | elapsed \(milliseconds(result.elapsed)) | \(counts)"
    }

    private static func milliseconds(_ duration: Duration) -> String {
        String(format: "%.1f ms", duration / .milliseconds(1))
    }

    private static let fixtures: [String: Data] = [
        TrialCase.introduction.rawValue: Data(#"""
            data: {"type":"response.output_text.delta","delta":"Open Skydive is an independent macOS desktop agent project."}

            data: {"type":"response.output_text.delta","delta":"\n\nIts goal is to let you guide your Mac by voice."}

            data: {"type":"response.completed","response":{"status":"completed"}}


            """#.utf8),
        TrialCase.correction.rawValue: Data(#"""
            data: {"type":"response.output_text.delta","delta":"Open Skydive 的目标是"}

            data: {"type":"response.output_text.delta","delta":"让你用语音控制 Mac。"}

            data: {"type":"response.completed","response":{"status":"completed"}}


            """#.utf8)
    ]
}
