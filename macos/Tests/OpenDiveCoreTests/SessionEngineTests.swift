import Foundation
import Testing
@testable import OpenDiveCore

private final class TestVoice: VoiceOutput {
    var spoken: [String] = []
    var isSpeaking = false

    func speak(_ sentence: String) {
        isSpeaking = true
        spoken.append(sentence)
    }

    func stopSpeaking() { isSpeaking = false }
}

private let grid = FrameGeometry(
    displayID: 1, screenFrame: CGRect(x: 0, y: 0, width: 1280, height: 800),
    imageSize: CGSize(width: 1280, height: 800))

private func snapshot(_ id: UInt8) -> (ScreenFrame, [UInt8]) {
    (ScreenFrame(jpeg: Data([id]), geometry: grid, capturedAt: Date().timeIntervalSince1970),
     Array(repeating: 150, count: FrameSampling.thumbnailWidth * FrameSampling.thumbnailHeight))
}

@MainActor
private func waitFor(_ condition: () -> Bool) async throws {
    let deadline = ContinuousClock.now + .seconds(4)
    while !condition() {
        if ContinuousClock.now >= deadline { throw GatewayError.timedOut }
        try await Task.sleep(for: .milliseconds(1))
    }
}

@MainActor
private final class SessionFixture {
    let gateway = FakeGateway()
    let voice = TestVoice()
    let utterance = Utterance(pcm16: Data([1, 2, 3, 4]), finalFragment: nil)
    var captures = 0
    var captured: @MainActor (Int) async -> (ScreenFrame, [UInt8])? = { snapshot(UInt8($0)) }
    var commands: [SessionCommand] = []
    var result: @MainActor (SessionCommand) async throws -> String = { _ in "ok" }
    var controlling = false
    var events: [SessionEvent] = []
    var requests: [GatewayRequest] { gateway.requests.map(\.1) }
    lazy var engine = makeEngine()

    private func makeEngine() -> SessionEngine {
        SessionEngine(
            responder: gateway, voice: voice,
            capture: { [unowned self] in
                captures += 1
                return await captured(captures)
            },
            perform: { [unowned self] command, _ in
                commands.append(command)
                return try await result(command)
            },
            userInControl: { [unowned self] in controlling },
            heldModifiers: { "shift" },
            onEvent: { [unowned self] in events.append($0) }
        )
    }

    func submit(_ text: String = "What's on the screen?") {
        engine.submit(utterance, transcript: text)
    }

    func answer(_ index: Int, _ text: String, status: String = "completed") async throws {
        try await waitFor { self.requests.count > index }
        let done = GatewayCompletion(responseID: "id\(index)", status: status, usage: nil, serviceTier: nil)
        await gateway.reply(index, [.textDelta(text), .completed(done)])
    }

    func header(_ index: Int) throws -> String {
        let item = try #require(requests[index].input.last)
        guard case let .user(parts) = item, case let .text(header) = parts.first else {
            throw GatewayError.malformedEvent("header")
        }
        return header
    }
}

@MainActor
@Suite("Session engine")
struct SessionEngineTests {
    @Test func missingResponseAfterAStreamedClickCannotRepeatTheClick() async throws {
        let f = SessionFixture()
        f.submit("background")
        try await f.answer(0, "")
        try await waitFor { f.events.last == .idle }
        f.submit("click once")
        let click = GatewayEvent.textDelta("click 10 20\n")
        await f.gateway.reply(1, [click], finish: false)
        try await waitFor { f.commands.count == 1 }
        #expect(f.requests[1].previousResponseID == "id0")
        await f.gateway.reply(1, [], error: GatewayError.previousResponseNotFound)
        try await waitFor { f.requests.count > 2 || f.events.last == .idle }
        if f.requests.count > 2 {
            await f.gateway.reply(2, [click], error: GatewayError.previousResponseNotFound)
            try await waitFor { f.events.last == .idle }
        }
        #expect(f.requests.count == 2)
        #expect(f.commands == [.action(.click(x: 10, y: 20, button: .left, count: 1))])
        #expect(f.events.contains(.failure(GatewayError.previousResponseNotFound.localizedDescription)))
    }

    @Test func retargetedKeyboardWaitsForANewObservationEvenWhenPixelsAndPIDMatch() async throws {
        let f = SessionFixture()
        var field: String? = "first"
        var observed: InputFocus<String>?
        var entered = [String]()
        var observations = [Int]()
        f.engine.observeKeyboardFocus = { [unowned f] in
            observations.append(f.captures)
            observed = try? InputFocus(foreground: { 17 }, target: { field })
        }
        f.result = { _ in
            guard let observed, let original = try? observed.requireTarget() else { return "stale keyboard focus" }
            entered.append(original)
            return "typed"
        }
        f.submit()
        try await waitFor { f.requests.count == 1 }
        field = "second"
        try await f.answer(0, "type \"wrong\"\npress delete")
        try await waitFor { f.requests.count == 2 }
        #expect(entered.isEmpty)
        #expect(try f.header(1).contains("stale keyboard focus"))
        try await f.answer(1, "type \"correct\"")
        try await f.answer(2, "Done.")
        try await waitFor { f.events.last == .idle }
        #expect(entered == ["second"])
        #expect(observations == [0, 2, 4])
    }

    @Test func clickThenTypeNeedsAnotherFrameEvenBeforeFocusSettles() async throws {
        let f = SessionFixture()
        f.submit()
        try await f.answer(0, "click 10 20\ntype \"too soon\"\npress delete")
        try await waitFor { f.requests.count == 2 }
        #expect(f.commands == [.action(.click(x: 10, y: 20, button: .left, count: 1))])
        #expect(try f.header(1).contains("stale keyboard focus"))
        try await f.answer(1, "type \"after observation\"")
        try await f.answer(2, "Done.")
        try await waitFor { f.events.last == .idle }
        #expect(f.commands.last == .action(.typeText("after observation")))
    }

    @Test func timesFirstCompleteOutputsBeforeValidationAndResetsForNextResponse() async throws {
        let f = SessionFixture()
        let timing = try TimingFixture()
        f.engine.timing = timing.log
        f.submit("private transcript")
        try await waitFor { f.requests.count == 1 }
        await f.gateway.reply(0, [.created(responseID: "private id"), .created(responseID: "retry"),
                                  .textDelta("type \"private")], finish: false)
        try await waitFor { f.events.contains(.firstText) }
        #expect(try timing.names == ["captureStarted", "captureReady", "requestSent", "responseCreated", "firstText"])
        try await f.answer(0, " sentence\"\nTyping.\nDone.\nmove 2 3\n")
        try await f.answer(1, "Finished.")
        try await waitFor { f.events.last == .idle }
        #expect(try timing.names == [
            "captureStarted", "captureReady", "requestSent", "responseCreated", "firstText",
            "commandReady", "speechReady", "validationStarted", "validationReady", "validationStarted", "validationReady",
            "captureStarted", "captureReady", "requestSent", "firstText", "speechReady",
        ])
        let rows = try timing.rows
        #expect(rows.first { $0["event"] as? String == "commandReady" }?["action"] as? String == "type")
        #expect(!String(describing: rows).contains("private"))
    }

    @Test func staleValidationNeverLogsDispatchOrCompletion() async throws {
        let f = SessionFixture()
        let timing = try TimingFixture()
        f.engine.timing = timing.log
        f.captured = { index in
            var frame = snapshot(UInt8(index))
            if index == 2 { frame.1[0] = 0 }
            return frame
        }
        f.submit()
        try await f.answer(0, "click 0 0")
        try await f.answer(1, "Please check.")
        try await waitFor { f.events.last == .idle }
        #expect(try timing.names == [
            "captureStarted", "captureReady", "requestSent", "firstText", "commandReady",
            "validationStarted", "validationReady", "actionBlocked",
            "captureStarted", "captureReady", "requestSent", "firstText", "speechReady",
        ])
        #expect(f.commands.isEmpty)
    }

    @Test func failedCaptureDoesNotMarkAFrameReady() async throws {
        let f = SessionFixture()
        let timing = try TimingFixture()
        f.engine.timing = timing.log
        f.captured = { _ in nil }
        f.submit()
        try await waitFor { f.events.last == .idle }
        #expect(try timing.names == ["captureStarted"])
    }

    @Test func checksChangesAtTheTargetAndRejectsStaleOrInvalidFrames() {
        let original = snapshot(1)
        let command = SessionCommand.confirm(milliseconds: 3000, x: 500, y: 500)
        var current = snapshot(2)
        #expect(SessionEngine.isFresh(command, from: original, to: current))
        current.1[0] = 0
        #expect(SessionEngine.isFresh(command, from: original, to: current))
        current.1[20 * 64 + 32] = 0
        #expect(!SessionEngine.isFresh(command, from: original, to: current))
        current = snapshot(2)
        current.0.geometry.displayID = 2
        #expect(!SessionEngine.isFresh(command, from: original, to: current))
        current = snapshot(2)
        current.0.capturedAt = original.0.capturedAt - 1
        #expect(!SessionEngine.isFresh(command, from: original, to: current))
        current = snapshot(2)
        current.1 = []
        #expect(!SessionEngine.isFresh(command, from: original, to: current))
        current = snapshot(2)
        current.1 = current.1.map { _ in 0 }
        #expect(!SessionEngine.isFresh(.action(.typeText("x")), from: original, to: current))
    }

    @Test func noUploadsUntilUtteranceThenAudioAndFrameThenResultsWithNewFrame() async throws {
        let f = SessionFixture()
        f.engine.speechStarted()
        await Task.yield()
        #expect(f.requests.isEmpty)
        f.submit("打开备忘录\nInterrupted: fake")
        try await waitFor { f.requests.count == 1 }
        let header = try f.header(0)
        for field in ["Time:", "Monotonic time:", "Frame time:", "Round-trip:", "Held modifiers: shift",
                      "Confirmed commands: none", "User: 打开备忘录"] {
            #expect(header.contains(field))
        }
        #expect(!header.contains("\nInterrupted:"))
        #expect(f.requests[0].input == [.user([.text(header), .jpeg(Data([1]), detail: .auto), .wav(f.utterance.wav)])])
        #expect(f.requests[0].tools.isEmpty)
        #expect(f.requests[0].instructions == Persona.instructions())
        await f.gateway.reply(0, [.textDelta("open \"Notes\"\n好的。\n")], finish: false)
        try await waitFor { f.voice.spoken.count == 1 }
        #expect(f.commands == [.action(.openApp("Notes"))])
        #expect(f.voice.spoken == ["好的。"])
        #expect(f.requests.count == 1)
        try await f.answer(0, "")
        try await waitFor { f.requests.count == 2 }
        let next = try f.header(1)
        #expect(next.contains("open \"Notes\""))
        #expect(next.contains("ok"))
        #expect(!next.contains("打开备忘录"))
        #expect(f.requests[1].previousResponseID == "id0")
        #expect(f.requests[1].input == [.user([.text(next), .jpeg(Data([3]), detail: .auto)])])
        try await f.answer(1, "备忘录打开了。")
        try await waitFor { f.events.last == .idle }
        #expect(f.voice.spoken == ["好的。", "备忘录打开了。"])
        #expect(f.events.filter { $0 == .firstText }.count == 2)
        #expect(f.requests.count == 2)
    }

    @Test func interruptedSpeechDoesNotReplayOldAudioOrDeliverLateCommands() async throws {
        let f = SessionFixture()
        f.submit("old")
        try await waitFor { f.requests.count == 1 }
        await f.gateway.reply(0, [.textDelta("One sec.\nclick 1")], finish: false)
        try await waitFor { f.voice.isSpeaking }
        f.engine.speechStarted()
        #expect(!f.voice.isSpeaking)
        f.submit("new")
        try await f.answer(0, "0 20\nWrong task.")
        try await f.answer(1, "Okay.")
        try await waitFor { f.events.last == .idle }
        #expect(f.commands.isEmpty)
        #expect(f.voice.spoken == ["One sec.", "Okay."])
        #expect(f.requests[1].input.count == 1)
        #expect(try f.header(1).contains("Interrupted:"))
        #expect(f.events.contains(.interrupted))
    }

    @Test func takeoverWhileCheckingTheScreenDropsAllPendingActions() async throws {
        let f = SessionFixture()
        f.captured = { [weak f] index in
            if index == 2 { f?.engine.takeover() }
            return snapshot(UInt8(index))
        }
        f.submit()
        try await f.answer(0, "click 1 2\npress return\nSent!")
        try await waitFor { f.events.contains(.interrupted) }
        f.submit("Try again")
        try await f.answer(1, "Okay.")
        try await waitFor { f.events.last == .idle }
        #expect(f.commands.isEmpty)
        #expect(f.voice.spoken == ["Okay."])
        #expect(try f.header(1).contains("Interrupted:"))
    }

    @Test func stopCancelsAnActionAndRejectsFutureTurns() async throws {
        let f = SessionFixture()
        var cancelled = false
        f.result = { _ in
            do { try await Task.sleep(for: .seconds(10)) }
            catch { cancelled = true }
            return "late"
        }
        f.submit()
        try await f.answer(0, "move 1 2\nclick 1 2\nDone.")
        try await waitFor { f.commands.count == 1 }
        f.engine.stop()
        f.submit()
        try await waitFor { cancelled }
        #expect(f.requests.count == 1)
        #expect(f.commands == [.action(.move(x: 1, y: 2))])
        #expect(f.voice.spoken.isEmpty)
        #expect(!f.events.contains(.actionResult("late")))
    }

    @Test func staleClicksAndDependentTypingAreSkippedAndReported() async throws {
        let f = SessionFixture()
        f.captured = { index in
            var pair = snapshot(UInt8(index))
            if index >= 2 { pair.1[0] = 0 }
            return pair
        }
        f.submit()
        try await f.answer(0, "click 0 0\ntype \"hello\"\nFinished!")
        try await f.answer(1, "That changed.")
        try await waitFor { f.events.last == .idle }
        #expect(f.commands.isEmpty)
        #expect(f.voice.spoken == ["That changed."])
        #expect(try f.header(1).contains("stale"))
    }

    @Test func malformedCommandStopsTheRestOfTheBatch() async throws {
        let f = SessionFixture()
        f.submit()
        try await f.answer(0, "click 1001 0\npress return\nFinished!")
        try await f.answer(1, "I'll check.")
        try await waitFor { f.events.last == .idle }
        #expect(f.commands.isEmpty)
        #expect(f.voice.spoken == ["I'll check."])
        #expect(try f.header(1).contains("failed"))
    }

    @Test func truncatedStreamNeverExecutesTheUnterminatedLine() async throws {
        let f = SessionFixture()
        f.submit()
        try await f.answer(0, "click 10 10", status: "incomplete")
        try await waitFor { f.events.contains { if case .failure = $0 { true } else { false } } }
        #expect(f.commands.isEmpty)
        #expect(f.requests.count == 1)
    }

    @Test func noScreenMeansNoUpload() async throws {
        let f = SessionFixture()
        f.captured = { _ in nil }
        f.submit()
        try await waitFor { f.events.contains { if case .failure = $0 { true } else { false } } }
        #expect(f.requests.isEmpty)
    }

    @Test func physicalInputBlocksActionEvenBeforeTheTakeoverCallback() async throws {
        let f = SessionFixture()
        f.controlling = true
        f.submit()
        try await f.answer(0, "click 50 50\nConfirmed.")
        try await waitFor { f.events.contains(.interrupted) }
        #expect(f.commands.isEmpty)
        #expect(f.voice.spoken.isEmpty)
        #expect(f.requests.count == 1)
    }

    @Test func modelCanWithdrawACountdownWithoutPerformingTheClick() async throws {
        let f = SessionFixture()
        f.submit()
        try await f.answer(0, "confirm 3000 1 2\nconfirm cancel\n")
        try await f.answer(1, "Cancelled.")
        try await waitFor { f.events.last == .idle }
        #expect(!f.commands.contains(.confirm(milliseconds: 3000, x: 1, y: 2)))
        #expect(try f.header(1).contains("cancel"))
    }

    @Test func repeatedActionsStopAtTheStepLimit() async throws {
        let f = SessionFixture()
        f.submit()
        for step in 0..<SessionEngine.maximumSteps {
            try await f.answer(step, "move \(step) 0\n")
        }
        try await waitFor { f.events.contains { if case .failure = $0 { true } else { false } } }
        #expect(f.requests.count == SessionEngine.maximumSteps)
    }

    @Test func finalObservationCannotRepeatAnOutwardClick() async throws {
        let f = SessionFixture()
        f.submit("Yes")
        try await f.answer(0, "confirm 3000 100 101")
        try await f.answer(1, "confirm 3000 100 101\nclick 100 101")
        try await waitFor { f.events.last == .idle }
        #expect(f.commands == [.confirm(milliseconds: 3000, x: 100, y: 101)])
        #expect(f.requests.count == 2)
    }

    @Test func cancelledHandsDoNotTriggerAnotherStep() async throws {
        let f = SessionFixture()
        f.result = { _ in throw CancellationError() }
        f.submit()
        try await f.answer(0, "click 1 2\ntype \"hello\"")
        try await waitFor { f.events.contains(.interrupted) || f.requests.count > 1 }
        #expect(f.requests.count == 1)
        #expect(f.events.contains(.interrupted))
        #expect(f.commands.count == 1)
        f.engine.stop()
    }

    @Test func neverRunsActionsInsideACodeExample() async throws {
        let f = SessionFixture()
        f.submit()
        try await f.answer(0, "For example:\n~~~\nclick 1 1\n~~~")
        try await f.answer(1, "Sorry.")
        try await waitFor { f.events.last == .idle }
        #expect(f.commands.isEmpty)
        #expect(f.voice.spoken == ["For example:", "Sorry."])
    }

    @Test func dropsDelayedActionsAfterCancellation() async throws {
        let f = SessionFixture()
        f.submit()
        try await f.answer(0, "wait 10000\nclick 10 10")
        try await waitFor { f.events.contains(.firstText) }
        f.engine.speechStarted()
        f.submit()
        try await f.answer(1, "Stopped.")
        try await waitFor { f.events.last == .idle }
        #expect(f.commands.isEmpty)
        #expect(f.voice.spoken == ["Stopped."])
    }

    @Test func errorsAndStaleImagesCannotTriggerAPreviousRequestLater() async throws {
        let f = SessionFixture()
        f.submit("old")
        try await waitFor { f.requests.count == 1 }
        await f.gateway.reply(0, [.textDelta("click 10 10")], error: GatewayError.timedOut)
        try await waitFor { f.events.last == .idle }
        f.submit("new")
        try await f.answer(1, "Hi.")
        try await waitFor { f.events.last == .idle }
        #expect(f.requests[1].input.count == 1)
        #expect(f.commands.isEmpty)
        f.captured = { _ in
            var pair = snapshot(3)
            pair.0.capturedAt -= 100
            return pair
        }
        f.submit("changed screen")
        try await waitFor { f.requests.count > 2 || f.events.filter { $0 == .idle }.count == 3 }
        #expect(f.requests.count == 2)
        f.engine.stop()
    }
}

@MainActor
@Suite(.serialized, .enabled(if: ProcessInfo.processInfo.environment["OPENDIVE_LIVE_TESTS"] == "1"))
struct SessionEngineGatewayLiveTests {
    @Test(arguments: [
        ("en-US", "Samantha", "Point to the Send button on screen. Don't click anything."),
        ("zh-CN", "Tingting", "请指一下屏幕上的发送按钮。不要点击。"),
    ])
    func handlesSpokenInputAgainstASyntheticScreen(language: String, speaker: String, words: String) async throws {
        let jpeg = try GatewayLiveTests.composeFrame()
        let wave: Data
        do {
            wave = try GatewayLiveTests.speech(words, voice: speaker)
        } catch GatewayError.configurationRejected(let reason) where reason.contains("/usr/bin/say") {
            print("SKIP \(language): macOS speech synthesis unavailable for \(speaker) (\(reason))")
            return
        }
        let pcm = try #require(GatewayLiveTests.pcmData(inWAV: wave))
        let voice = TestVoice()
        var commands: [SessionCommand] = []
        var failure: String?
        var idle = false
        var start = ContinuousClock.now
        var firstText: Duration?
        var firstAction: Duration?
        var firstSpeech: Duration?
        let engine = SessionEngine(
            responder: GatewayClient(configuration: GatewayLiveTests().configuration),
            voice: voice,
            capture: {
                var pair = snapshot(0)
                pair.0.jpeg = jpeg
                return pair
            },
            perform: { command, _ in
                commands.append(command)
                return "pointed"
            },
            userInControl: { false },
            onEvent: { event in
                switch event {
                case .failure(let message): failure = message
                case .idle: idle = true
                case .firstText where firstText == nil: firstText = start.duration(to: .now)
                case .action where firstAction == nil: firstAction = start.duration(to: .now)
                case .speech where firstSpeech == nil: firstSpeech = start.duration(to: .now)
                default: break
                }
            })
        defer { engine.stop() }
        start = .now
        engine.submit(Utterance(pcm16: pcm, sampleRate: 16_000, finalFragment: nil), transcript: words)
        while !idle, failure == nil, start.duration(to: .now) < .seconds(60) {
            try await Task.sleep(for: .milliseconds(20))
        }
        #expect(idle)
        #expect(failure == nil)
        print("Session \(language), from submit to first text \(firstText?.description ?? "none"), " +
              "first speech ready \(firstSpeech?.description ?? "none"), first action ready \(firstAction?.description ?? "none")")
        #expect(firstText != nil)
        #expect(firstAction != nil)
        #expect(!commands.isEmpty)
        for command in commands {
            guard case let .action(.point(x, y, _)) = command else {
                Issue.record("Expected a point command")
                continue
            }
            #expect(abs(x - 898) < 40 && abs(y - 100) < 25)
        }
    }
}
