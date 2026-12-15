import Foundation

/// Why OpenDive can't hear or speak, in one line the user can act on.
enum VoiceIOError: LocalizedError, Equatable, Sendable {
    /// The user has not allowed the microphone.
    case microphoneDenied
    /// No input device is connected.
    case noMicrophone
    /// The audio system refused to start.
    case audioUnavailable

    var errorDescription: String? {
        switch self {
        case .microphoneDenied:
            String(localized: "voice.error.microphoneDenied",
                   defaultValue: "OpenDive can’t hear you. Allow the microphone in System Settings › Privacy & Security › Microphone.",
                   comment: "Shown or spoken when microphone permission is off.")
        case .noMicrophone:
            String(localized: "voice.error.noMicrophone",
                   defaultValue: "No microphone found. Connect one to keep talking.",
                   comment: "Shown when no audio input device is available.")
        case .audioUnavailable:
            String(localized: "voice.error.audioUnavailable",
                   defaultValue: "OpenDive couldn’t start audio. It will try again when a device is connected.",
                   comment: "Shown when the audio engine fails to start.")
        }
    }
}
