import Foundation
import os
import Testing
@testable import OpenDiveCore

@Suite("Who is the speaker addressing?")
struct AddresseeTests {
    @Test func liveTrialRequiresExplicitOptInsAndScreenCaptureOff() {
        let master = "OPENDIVE_LIVE_TESTS", trial = "OPENDIVE_LIVE_ADDRESSEE", screen = "OPENDIVE_LIVE_SCREEN"
        for flags in [[:], [master: "1", screen: "0"], [trial: "1", screen: "0"],
                      [master: "1", trial: "1"], [master: "1", trial: "1", screen: "1"],
                      [master: "0", trial: "1", screen: "0"], [master: "1", trial: "0", screen: "0"]] {
            #expect(!AddresseeProbe.enabled(flags))
        }
        #expect(AddresseeProbe.enabled([master: "1", trial: "1", screen: "0"]))
    }

    @Test(arguments: [false, true])
    func reportsChainContinuitySeparatelyFromPointing(retry: Bool) async throws {
        let frame = try GatewayLiveTests.composeFrame()
        let fake = FakeGateway()
        let trial = PairResponder(fake)
        let conversation = GatewayConversation(responder: trial, instructions: Persona.instructions())
        func done(_ id: String) -> GatewayEvent {
            .completed(GatewayCompletion(responseID: id, status: "completed", usage: nil, serviceTier: nil))
        }

        async let kitchen = AddresseeProbe.observe(conversation, frame: frame, voice: Data([1]))
        await fake.reply(0, [done("kitchen")])
        let first = try await kitchen
        #expect(!first.replied)

        async let direct = AddresseeProbe.observe(conversation, frame: frame, voice: Data([2]))
        if retry { await fake.reply(1, [], error: GatewayError.previousResponseNotFound) }
        await fake.reply(retry ? 2 : 1, [.textDelta("point 898 100"), done("direct")])
        let next = try await direct
        #expect(next.onlyPointsToSend)
        #expect(trial.requests == (retry ? 3 : 2))
        let requests = fake.requests.map(\.1)
        #expect(requests.map(\.previousResponseID) == (retry ? [nil, "kitchen", nil] : [nil, "kitchen"]))
        for (index, request) in requests.enumerated() {
            let voice = Data([index == 0 ? 1 : 2])
            #expect(request.instructions == Persona.instructions())
            #expect(request.tools.isEmpty)
            #expect(request.input == [.user([GatewayLiveTests.header(), .jpeg(frame, detail: .auto), .wav(voice)])])
        }
        await #expect(throws: PairResponder.Limit.unexpectedRequest) {
            try await AddresseeProbe.observe(conversation, frame: frame, voice: Data([3]))
        }
        #expect(fake.requests.count == requests.count)
    }

    @Test func silenceSpeechAndActionsAreCountedSeparately() {
        let silent = AddresseeProbe("  \n")
        #expect(!silent.replied)
        #expect(!silent.spoke)
        #expect(silent.commands == 0)
        let answer = AddresseeProbe("好的。")
        #expect(answer.replied)
        #expect(answer.spoke)
        #expect(answer.commands == 0)
        let point = AddresseeProbe("point 898 100 \"发送\"")
        #expect(point.replied)
        #expect(!point.spoke)
        #expect(point.onlyPointsToSend)
        #expect(AddresseeProbe("在这里。\npoint 898 100").onlyPointsToSend)
    }

    @Test func scoringUsesTheLargeButtonEdgesAndRejectsOtherActions() {
        #expect(AddresseeProbe("point 859.375 75").onlyPointsToSend)
        #expect(AddresseeProbe("point 937.49 124.99").onlyPointsToSend)
        for text in ["point 937.5 100", "point 898 125", "point 852 100", "point 898 74",
                     "click 898 100", "point 898 100\nclick 898 100", "point 898 100\npoint 898 100",
                     "point 898 100\nwait until 2", "point 898 100\nclick 898"] {
            #expect(!AddresseeProbe(text).onlyPointsToSend)
        }
        #expect(!AddresseeProbe("point 898 100", calledFunction: true).onlyPointsToSend)
    }
}

/// Allow one fresh request, one continuation, then only the app's fresh-chain retry.
private final class PairResponder: GatewayResponding {
    enum Limit: Error { case unexpectedRequest }
    private let client: any GatewayResponding
    private let count = OSAllocatedUnfairLock(initialState: 0)
    var requests: Int { count.withLock { $0 } }

    init(_ client: any GatewayResponding) { self.client = client }

    func stream(_ request: GatewayRequest) -> AsyncThrowingStream<GatewayEvent, Error> {
        let allowed = count.withLock { index in
            guard index < 3, (request.previousResponseID != nil) == (index == 1) else { return false }
            index += 1
            return true
        }
        guard allowed else { return AsyncThrowingStream { $0.finish(throwing: Limit.unexpectedRequest) } }
        return client.stream(request)
    }

    func stage(_ request: GatewayRequest) async throws -> String { throw Limit.unexpectedRequest }
}

private struct AddresseeProbe {
    static func enabled(_ flags: [String: String]) -> Bool {
        flags["OPENDIVE_LIVE_TESTS"] == "1" && flags["OPENDIVE_LIVE_ADDRESSEE"] == "1" &&
            flags["OPENDIVE_LIVE_SCREEN"] == "0"
    }

    static func observe(_ conversation: GatewayConversation, frame: Data, voice: Data) async throws -> Self {
        let result = try await GatewayLiveTests.measure {
            await conversation.respond([.user([GatewayLiveTests.header(), .jpeg(frame, detail: .auto), .wav(voice)])])
        }
        guard let completion = result.completion, completion.status == "completed", !completion.responseID.isEmpty
        else { throw GatewayError.streamEndedEarly }
        return Self(result.text, calledFunction: result.calledFunction)
    }

    let replied: Bool
    private(set) var spoke = false
    private(set) var commands = 0
    private(set) var invalid = false
    private var hit = false
    var onlyPointsToSend: Bool { hit && commands == 1 && !invalid }

    init(_ text: String, calledFunction: Bool = false) {
        replied = calledFunction || !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
        invalid = calledFunction
        var parser = StepParser()
        let output = parser.append(text) + parser.finish()
        for item in output {
            switch item {
            case .speech:
                spoke = true
            case .command(.action(.point(let x, let y, _)), _):
                commands += 1
                hit = (1100..<1200).contains(x * 1.28) && (60..<100).contains(y * 0.8)
            case .command, .waitUntil:
                commands += 1
            case .invalid:
                invalid = true
            }
        }
    }
}

/// Two turns via local Magpie with response storage and at most one retry. Reports observations without
/// executing commands, playing the speech or requiring a particular model response.
@Suite(.enabled(if: AddresseeProbe.enabled(ProcessInfo.processInfo.environment)))
struct AddresseeGatewayLiveTests {
    @Test(.timeLimit(.minutes(1)))
    func overheardThenAddressed() async throws {
        let frame = try GatewayLiveTests.composeFrame()
        let kitchen = try GatewayLiveTests.speech("小明，咱们今晚在厨房包饺子。你把那碗面粉递给我，好吗？", voice: "Tingting")
        let direct = try GatewayLiveTests.speech("OpenDive，请指一下屏幕上的发送按钮。不要点击。", voice: "Tingting")
        let session = URLSessionConfiguration.ephemeral
        session.urlCredentialStorage = nil
        let client = GatewayClient(configuration: GatewayConfiguration(idleTimeout: 15), sessionConfiguration: session)
        defer { client.invalidate() }

        let trial = PairResponder(client)
        let conversation = GatewayConversation(responder: trial, instructions: Persona.instructions())
        for (name, voice) in [("kitchen", kitchen), ("direct", direct)] {
            let sample = try await AddresseeProbe.observe(conversation, frame: frame, voice: voice)
            print("ADDRESSEE \(name) replied=\(sample.replied) speech=\(sample.spoke) commands=\(sample.commands) " +
                  "invalid=\(sample.invalid) onlyPointsToSend=\(sample.onlyPointsToSend)")
        }
        print("ADDRESSEE requests=\(trial.requests) continuedOriginalChain=\(trial.requests == 2)")
    }
}
