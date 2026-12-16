import Foundation
import os

/// A session's ears and mouth, sharing one audio engine so echo cancellation covers OpenDive's
/// own voice. Start it when the session starts and stop it when the session ends.
///
/// - `listener` reports what the user says (`ListenerEvent`).
/// - `voice` is the session's `VoiceOutput`; `voice.onStartedSpeaking` gives the time the reply
///   became audible.
final class VoiceIO: @unchecked Sendable {
    private static let log = Logger(subsystem: "ai.opendive.mac", category: "voice")

    let listener: Listener
    let voice: any SpeechVoice

    private let host = AudioEngineHost()
    private let playback = PlaybackReference()

    /// `voiceFactory` builds the session's voice on this engine and echo reference.
    init(voiceFactory: (AudioEngineHost, PlaybackReference) -> any SpeechVoice) {
        let selected = voiceFactory(host, playback)
        voice = selected
        listener = Listener(microphone: Microphone(host: host), playback: playback, voice: selected)
        host.onStateChange = { [weak self] state in
            self?.listener.engineStateChanged(state)
            self?.voice.engineStateChanged(state)
        }
    }

    /// Adds a tap for live transport on the same echo-cancelled microphone signal. It runs on the
    /// microphone's serial queue, not in the audio I/O render block.
    func setLiveTap(_ tap: MicrophoneTap?) {
        listener.setLiveTap(tap)
    }

    /// Starts listening and, when `warmsVoice` is set, warms up the voice. Throws `VoiceIOError` when
    /// the microphone can't be used.
    func start(warmsVoice: Bool = true, onEvent: @escaping @Sendable (ListenerEvent) -> Void) async throws {
        try await listener.start(onEvent: onEvent)
        if warmsVoice { voice.warmUp() }
        Self.log.info("Voice I/O started")
    }

    /// Stops speaking and listening and releases the microphone and speaker.
    func stop() async {
        voice.stopSpeaking()
        await listener.stop()
        await host.stop()
        Self.log.info("Voice I/O stopped")
    }
}
