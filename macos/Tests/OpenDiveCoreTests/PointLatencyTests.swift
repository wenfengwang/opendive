import Foundation
import Testing
@testable import OpenDiveCore

@Suite("Spoken pointing latency")
struct PointLatencyTests {
    @Test func requiresBothOptInsAndScreenCaptureOff() {
        let master = "OPENDIVE_LIVE_TESTS", detail = "OPENDIVE_LIVE_DETAIL", screen = "OPENDIVE_LIVE_SCREEN"
        for flags in [[:], [master: "1", screen: "0"], [detail: "1", screen: "0"],
                      [master: "1", detail: "1"], [master: "1", detail: "1", screen: "1"]] {
            #expect(!DetailTrial.enabled(flags))
        }
        #expect(DetailTrial.enabled([master: "1", detail: "1", screen: "0"]))
    }

    @Test func fourPairsReverseOrderAndChangeOnlyImageDetail() throws {
        let en = Data([1]), zh = Data([2])
        let trials = try DetailTrial.prepare(english: en, mandarin: zh)
        #expect(trials.map { $0.language + "-" + $0.detail.rawValue } ==
                ["en-auto", "en-low", "zh-low", "zh-auto", "en-low", "en-auto", "zh-auto", "zh-low"])
        let jpeg = try GatewayLiveTests.composeFrame(smallSend: true)
        var headers: [GatewayContent] = []
        for trial in trials {
            guard case .user(let parts) = trial.request.input.first, case .text(let header) = parts.first else {
                Issue.record("Missing header")
                return
            }
            #expect(header.hasSuffix("User: "))
            headers.append(.text(header))
            let audio = trial.language == "en" ? en : zh
            #expect(trial.request == GatewayRequest(
                input: [.user([.text(header), .jpeg(jpeg, detail: trial.detail), .wav(audio)])],
                instructions: Persona.instructions()
            ))
        }
        for i in stride(from: 0, to: headers.count, by: 2) {
            #expect(headers[i] == headers[i + 1])
            #expect(!headers[..<i].contains(headers[i]))
        }
    }

    private func end(_ status: String = "completed") -> GatewayEvent {
        .completed(.init(responseID: "synthetic", status: status, usage: nil, serviceTier: nil))
    }

    @Test func firstTextAndCompletePointHaveSeparateClocks() {
        var sample = PointSample()
        sample.observe(.textDelta(""), at: 0.1)
        sample.observe(.textDelta("Here.\npoi"), at: 0.2)
        sample.observe(.textDelta("nt 125 900"), at: 0.3)
        #expect(sample.pointReady == nil)
        sample.observe(.textDelta("\n"), at: 0.4)
        sample.observe(end(), at: 0.5)
        #expect(sample.timing.firstText == 0.2)
        #expect(sample.pointReady == 0.4)
        #expect(sample.timing.completed == 0.5)
        #expect(sample.hit)
    }

    @Test func finalLineRequiresSuccessfulCompletion() {
        var sample = PointSample()
        sample.observe(.textDelta("point 125 900"), at: 0.3)
        var interrupted = sample
        interrupted.observe(end("incomplete"), at: 0.4)
        #expect(!interrupted.hit)
        #expect(interrupted.pointReady == nil)
        sample.observe(end(), at: 0.5)
        #expect(sample.pointReady == 0.5)
        #expect(sample.hit)
    }

    @Test func lateActionsAndMissesAreExcluded() {
        for text in ["point 150 900\n", "point 125 900\nclick 125 900\n", "point 125 900\npoint 125 900\n"] {
            var sample = PointSample()
            sample.observe(.textDelta(text), at: 0.3)
            sample.observe(end(), at: 0.4)
            #expect(!sample.hit)
        }
        var sample = PointSample()
        sample.observe(.textDelta("point 125 900\n"), at: 0.3)
        sample.observe(.functionCall(.init(callID: "synthetic", name: "open", arguments: "{}")), at: 0.4)
        sample.observe(end(), at: 0.5)
        #expect(!sample.hit)
    }
}

private struct DetailTrial {
    let language: String
    let detail: GatewayImageDetail
    let request: GatewayRequest

    static func enabled(_ flags: [String: String]) -> Bool {
        flags["OPENDIVE_LIVE_TESTS"] == "1" && flags["OPENDIVE_LIVE_DETAIL"] == "1" &&
            flags["OPENDIVE_LIVE_SCREEN"] == "0"
    }

    static func prepare(english: Data, mandarin: Data) throws -> [Self] {
        let jpeg = try GatewayLiveTests.composeFrame(smallSend: true)
        guard case .text(let header) = GatewayLiveTests.header() else { throw GatewayError.malformedEvent("header") }
        let pairs: [(String, Data, [GatewayImageDetail])] = [
            ("en", english, [.auto, .low]), ("zh", mandarin, [.low, .auto]),
            ("en", english, [.low, .auto]), ("zh", mandarin, [.auto, .low]),
        ]
        var trials: [Self] = []
        for (index, pair) in pairs.enumerated() {
            // Vary the synthetic clock across pairs to avoid repeating a whole prompt verbatim.
            let stamp = header.replacingOccurrences(of: "10:02:11", with: "10:02:2\(index)")
            for detail in pair.2 {
                let request = GatewayRequest(
                    input: [.user([.text(stamp), .jpeg(jpeg, detail: detail), .wav(pair.1)])],
                    instructions: Persona.instructions()
                )
                trials.append(Self(language: pair.0, detail: detail, request: request))
            }
        }
        return trials
    }
}

private struct PointSample {
    var timing = GatewayLiveTests.Timing(firstText: nil, completed: 0, text: "")
    private var parser = StepParser()
    private(set) var pointReady: TimeInterval?
    private(set) var grid = "-"
    private(set) var commands = 0
    var hit: Bool { GatewayLiveTests.pointsOnlyToSmallSend(timing) }

    mutating func observe(_ event: GatewayEvent, at elapsed: TimeInterval) {
        let outputs: [StepOutput]
        switch event {
        case .created: return
        case .functionCall:
            timing.calledFunction = true
            return
        case .textDelta(let text):
            if !text.isEmpty, timing.firstText == nil { timing.firstText = elapsed }
            timing.text += text
            outputs = parser.append(text)
        case .completed(let completion):
            timing.completed = elapsed
            timing.completion = completion
            guard completion.status == "completed" else { return }
            outputs = parser.finish()
        }
        for output in outputs {
            if case .speech = output { continue }
            commands += 1
            if case .command(.action(.point(let x, let y, _)), _) = output, pointReady == nil {
                pointReady = elapsed
                grid = "\(x),\(y)"
            }
        }
    }
}

/// Exactly four pairs at most, using file-rendered voices, no transcript and no action executor.
@Suite(.enabled(if: DetailTrial.enabled(ProcessInfo.processInfo.environment)))
struct PointLatencyGatewayLiveTests {
    @Test(.timeLimit(.minutes(2)))
    func compareImageDetail() async throws {
        let trials = try DetailTrial.prepare(
            english: GatewayLiveTests.speech("Point to the Send button on screen. Don't click anything.", voice: "Samantha"),
            mandarin: GatewayLiveTests.speech("请指一下屏幕上的发送按钮。不要点击。", voice: "Tingting")
        )
        let session = URLSessionConfiguration.ephemeral
        session.urlCredentialStorage = nil
        let client = GatewayClient(configuration: GatewayConfiguration(idleTimeout: 15), sessionConfiguration: session)
        defer { client.invalidate() }
        for (index, trial) in trials.enumerated() {
            try Task.checkCancellation()
            var sample = PointSample()
            let start = ProcessInfo.processInfo.systemUptime
            for try await event in client.stream(trial.request) {
                sample.observe(event, at: ProcessInfo.processInfo.systemUptime - start)
            }
            guard sample.timing.completion != nil else { throw GatewayError.streamEndedEarly }
            let ms = sample.pointReady.map { String(format: "%.2f", $0 * 1_000) } ?? "-"
            GatewayLiveTests.report("\(index + 1) \(trial.language) \(trial.detail.rawValue)", sample.timing)
            print("POINT ms=\(ms) grid=\(sample.grid) hit=\(sample.hit) commands=\(sample.commands) " +
                  "function=\(sample.timing.calledFunction)")
        }
    }
}
