import Foundation
import os

/// A session's ears and mouth, sharing one audio engine so echo cancellation covers OpenDive's
/// own voice. Start it when the session starts and stop it when the session ends.
///
/// - `listener` reports what the user says (`ListenerEvent`).
/// - `voice` is the session's `VoiceOutput`; `voice.onStartedSpeaking` gives the time the reply
///   became audible, for the timing log.
final class VoiceIO: @unchecked Sendable {
    private static let log = Logger(subsystem: "ai.opendive.mac", category: "voice")

    let listener: Listener
    let voice: Voice

    private let host = AudioEngineHost()

    init() {
        let playback = PlaybackReference()
        listener = Listener(microphone: Microphone(host: host), playback: playback)
        voice = Voice(host: host, playback: playback)

        let listener = listener, voice = voice
        host.onStateChange = { state in
            listener.engineStateChanged(state)
            voice.engineStateChanged(state)
        }
    }

    /// Starts listening and loads the voices. Throws `VoiceIOError` when the microphone can't be used.
    func start(onEvent: @escaping @Sendable (ListenerEvent) -> Void) async throws {
        try await listener.start(onEvent: onEvent)
        voice.warmUp()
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
