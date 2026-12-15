import Foundation
import OpenDiveCore

/// The spoken output of a session. `Voice` is the local system synthesizer; `OpenAIVoice` uses
/// OpenAI Realtime speech while sharing the engine, echo reference and barge-in gate.
protocol SpeechVoice: VoiceOutput, AnyObject, Sendable {
    var lastPlaybackEnd: TimeInterval? { get }
    var onStartedSpeaking: (@Sendable (TimeInterval) -> Void)? { get set }
    var onFinishedSpeaking: (@Sendable () -> Void)? { get set }

    /// Loads or warms whatever the voice needs before its first sentence.
    func warmUp()
    /// Holds new playback at once; returns when an already queued reply was muted, if it was.
    func speechStarted(at onset: TimeInterval) -> TimeInterval?
    func acknowledgeSpeechStart(at onset: TimeInterval)
    func listenerStopped()
    /// The audio engine was rebuilt or lost its device.
    func engineStateChanged(_ state: AudioEngineHost.State)
}
