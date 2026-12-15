import Foundation
import Observation

enum SpeechEvent: Sendable {
    case partial(String), final(String), failure(SpeechFailure)
}

enum SpeechFailure: String, Error {
    case bundle = "Open the bundled app to use dictation."
    case microphone = "Allow Microphone access in Privacy & Security to dictate."
    case speech = "Allow Speech Recognition in Privacy & Security to dictate."
    case unavailable = "On-device dictation is unavailable for this language. Try typing instead."
    case interrupted = "Dictation was interrupted. Try again or type your request."
    case noAudio = "No microphone input is available."
    case timedOut = "Dictation timed out. Try a shorter request."
}

@MainActor
protocol SpeechSource: AnyObject {
    var accessFailure: SpeechFailure? { get }
    func authorize() async throws
    func listen(_ language: VoiceInput.Language, receive: @escaping @MainActor @Sendable (SpeechEvent) -> Void) throws
    func finish()
    func cancel()
}

/// One utterance per explicit start. Only final results reach the composer.
@MainActor
@Observable
public final class VoiceInput {
    public enum Language: String, Sendable { case english = "en-US", mandarin = "zh-CN" }
    public enum Phase: Equatable, Sendable { case idle, authorizing, listening, finishing, failed(String) }
    public enum Result: Equatable, Sendable { case text(String), pause, stop }

    public private(set) var phase: Phase = .idle
    public private(set) var partialText = ""
    public var isActive: Bool { session != nil }

    private let source: any SpeechSource
    private var session: UUID?
    @ObservationIgnored private(set) var authorization: Task<Void, Never>?
    @ObservationIgnored private var deadline: Task<Void, Never>?
    @ObservationIgnored private var onResult: (@MainActor (Result) -> Void)?

    public convenience init() { self.init(source: AppleSpeech()) }

    init(source: any SpeechSource) { self.source = source }

    isolated deinit {
        authorization?.cancel()
        deadline?.cancel()
        if session != nil { source.cancel() }
    }

    /// Call only from the user's dictation action. A repeated start is ignored.
    public func start(language: Language, onResult: @escaping @MainActor (Result) -> Void) {
        guard !isActive else { return }
        let id = UUID()
        session = id
        phase = .authorizing
        self.onResult = onResult
        authorization = Task { [weak self, source] in
            do {
                try Task.checkCancellation()
                try await source.authorize()
                guard let self, self.session == id else { return }
                try source.listen(language) { [weak self] event in
                    self?.handle(event, session: id)
                }
                guard self.session == id else { return }
                self.phase = .listening
                self.expire(id, after: .seconds(55))
            } catch {
                self?.handle(.failure(error as? SpeechFailure ?? .interrupted), session: id)
            }
        }
    }

    /// Done stops capture and waits briefly for the final transcript.
    public func finish() {
        guard let id = session, phase == .listening else { return }
        phase = .finishing
        expire(id, after: .seconds(5))
        source.finish()
    }

    /// Mute, Stop and session teardown discard any unfinished speech immediately.
    public func cancel() {
        let active = isActive
        session = nil
        authorization?.cancel()
        authorization = nil
        deadline?.cancel()
        deadline = nil
        onResult = nil
        partialText = ""
        phase = .idle
        if active { source.cancel() }
    }

    private func expire(_ id: UUID, after delay: Duration) {
        deadline?.cancel()
        deadline = Task { [weak self] in
            do { try await Task.sleep(for: delay) } catch { return }
            self?.handle(.failure(.timedOut), session: id)
        }
    }

    private func handle(_ event: SpeechEvent, session id: UUID) {
        guard session == id else { return }
        // A user can revoke access after Done, while the final text is in flight.
        if phase != .authorizing, let revoked = source.accessFailure {
            cancel()
            phase = .failed(revoked.rawValue)
            return
        }
        switch event {
        case .partial(let text):
            partialText = text
        case .failure(let failure):
            cancel()
            phase = .failed(failure.rawValue)
        case .final(let transcript):
            let deliver = onResult
            cancel()
            let text = transcript.trimmingCharacters(in: .whitespacesAndNewlines)
            let command = text.lowercased().trimmingCharacters(in: CharacterSet(charactersIn: ".!。！"))
            switch command {
            case "pause", "pause task", "暂停", "暂停任务": deliver?(.pause)
            case "stop", "stop task", "停止", "停止任务": deliver?(.stop)
            case "": break
            default: deliver?(.text(text))
            }
        }
    }
}
