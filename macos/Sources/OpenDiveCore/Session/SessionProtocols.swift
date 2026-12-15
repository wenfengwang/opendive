import Foundation

/// Speaks the model's reply sentence by sentence; `stopSpeaking()` silences it at once (barge-in).
public protocol VoiceOutput: AnyObject {
    func speak(_ sentence: String)
    func stopSpeaking()
    var isSpeaking: Bool { get }
}

/// Performs an action on the Mac and returns a short result for the model.
public protocol ComputerHands: AnyObject {
    func perform(_ action: ComputerAction, geometry: FrameGeometry?) async throws -> String
}

/// Whether the user is using the physical mouse or keyboard right now.
public protocol TakeoverState: AnyObject, Sendable {
    var userIsInControl: Bool { get }
}

/// What the local speech detector heard.
public enum SpeechSignal: Sendable {
    case started(at: TimeInterval)
    case partial(String)
    case ended(at: TimeInterval, transcript: String)
}
