import Testing
@testable import OpenDiveSpeech

@MainActor
private final class FakeSpeech: SpeechSource {
    var denied = false
    var accessFailure: SpeechFailure? { denied ? .microphone : nil }
    var unavailable = false
    var requests = 0
    var languages = [VoiceInput.Language]()
    var callbacks = [@MainActor @Sendable (SpeechEvent) -> Void]()
    var finishes = 0
    var cancellations = 0

    func authorize() async throws {
        requests += 1
        if denied { throw SpeechFailure.microphone }
    }

    func listen(_ language: VoiceInput.Language, receive: @escaping @MainActor @Sendable (SpeechEvent) -> Void) throws {
        if unavailable { throw SpeechFailure.unavailable }
        languages.append(language)
        callbacks.append(receive)
    }

    func finish() { finishes += 1 }
    func cancel() { cancellations += 1 }
}

@Suite(.timeLimit(.minutes(1)))
@MainActor
struct VoiceInputTests {
    @Test func dictationRequiresAnExplicitStartAndOnlyCommitsOneFinal() async throws {
        let source = FakeSpeech()
        let input = VoiceInput(source: source)
        var results = [VoiceInput.Result]()
        #expect(source.requests == 0)
        #expect(!input.isActive)
        input.start(language: .mandarin) { results.append($0) }
        #expect(input.phase == .authorizing)
        input.start(language: .english) { _ in Issue.record("Duplicate start") }
        await input.authorization?.value
        #expect(input.phase == .listening)
        #expect(source.languages == [.mandarin])
        let emit = try #require(source.callbacks.first)
        emit(.partial("停止"))
        #expect(input.partialText == "停止")
        #expect(results.isEmpty)
        input.finish()
        input.finish()
        #expect(source.finishes == 1)
        #expect(input.phase == .finishing)
        emit(.final("  停止自动排版。  "))
        emit(.final("停止"))
        #expect(input.phase == .idle)
        #expect(input.partialText.isEmpty)
        #expect(results == [.text("停止自动排版。")])
        #expect(source.cancellations == 1)
    }

    @Test func cancellationBeforeAuthorizationNeverStartsCapture() async {
        let source = FakeSpeech()
        let input = VoiceInput(source: source)
        input.start(language: .english) { _ in Issue.record("Unexpected result") }
        let task = input.authorization
        input.cancel()
        await task?.value
        #expect(source.languages.isEmpty)
        #expect(input.phase == .idle)
    }

    @Test func muteOrEndDiscardsPendingTextAndSeparatesSessions() async throws {
        let source = FakeSpeech()
        let input = VoiceInput(source: source)
        var results = [VoiceInput.Result]()
        input.start(language: .english) { results.append($0) }
        await input.authorization?.value
        let old = try #require(source.callbacks.first)
        old(.partial("private"))
        input.finish()
        input.cancel()
        #expect(input.partialText.isEmpty)
        input.start(language: .mandarin) { results.append($0) }
        await input.authorization?.value
        old(.final("stop"))
        old(.partial("old"))
        old(.failure(.interrupted))
        #expect(input.phase == .listening)
        #expect(input.partialText.isEmpty)
        #expect(results.isEmpty)
        let current = try #require(source.callbacks.last)
        current(.final("暂停。"))
        #expect(results == [.pause])
    }

    @Test func onlyStandaloneFinalCommandsAreHandledLocally() async throws {
        let source = FakeSpeech()
        let input = VoiceInput(source: source)
        var results = [VoiceInput.Result]()
        for text in ["Stop!", "Pause task.", "停止任务。", "Please stop reading", "   "] {
            input.start(language: .english) { results.append($0) }
            await input.authorization?.value
            let emit = try #require(source.callbacks.last)
            emit(.final(text))
        }
        #expect(results == [.stop, .pause, .stop, .text("Please stop reading")])
        #expect(!input.isActive)
    }

    @Test func permissionDenialAndUnavailableLocalRecognitionFailClosed() async {
        let source = FakeSpeech()
        let input = VoiceInput(source: source)
        source.denied = true
        input.start(language: .english) { _ in Issue.record("Unauthorized") }
        await input.authorization?.value
        #expect(input.phase == .failed(SpeechFailure.microphone.rawValue))
        source.denied = false
        source.unavailable = true
        input.start(language: .mandarin) { _ in Issue.record("Unavailable") }
        await input.authorization?.value
        #expect(input.phase == .failed(SpeechFailure.unavailable.rawValue))
        #expect(source.callbacks.isEmpty)
    }

    @Test func interruptionCancelsCaptureAndDropsLateFinal() async throws {
        let source = FakeSpeech()
        let input = VoiceInput(source: source)
        input.start(language: .english) { _ in Issue.record("Result after interruption") }
        await input.authorization?.value
        let emit = try #require(source.callbacks.first)
        emit(.partial("unfinished"))
        emit(.failure(.interrupted))
        emit(.final("late"))
        #expect(input.phase == .failed(SpeechFailure.interrupted.rawValue))
        #expect(input.partialText.isEmpty)
        #expect(source.cancellations == 1)
    }

    @Test func revokedAccessDiscardsFinalEvenAfterDone() async throws {
        let source = FakeSpeech()
        let input = VoiceInput(source: source)
        input.start(language: .english) { _ in Issue.record("Result after revocation") }
        await input.authorization?.value
        let emit = try #require(source.callbacks.first)
        emit(.partial("unfinished"))
        input.finish()
        source.denied = true
        emit(.final("Stop"))
        #expect(input.phase == .failed(SpeechFailure.microphone.rawValue))
        #expect(!input.isActive)
        #expect(input.partialText.isEmpty)
        #expect(source.cancellations == 1)
    }

    @Test func releasingTheComposerTearsDownActiveSpeech() async throws {
        let source = FakeSpeech()
        var input: VoiceInput? = VoiceInput(source: source)
        input?.start(language: .english) { _ in Issue.record("Unexpected delivery") }
        await input?.authorization?.value
        let emit = try #require(source.callbacks.first)
        input = nil
        #expect(source.cancellations == 1)
        emit(.final("Stop"))
    }
}
