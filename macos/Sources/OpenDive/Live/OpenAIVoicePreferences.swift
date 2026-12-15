import Foundation

/// Settings for the OpenAI Realtime voice used to speak assistant labels.
///
/// The API key is optional: when it is empty, the ChatGPT OAuth access token is used. The file is
/// kept private (directory 0700, file 0600) alongside the ChatGPT credentials.
struct OpenAIVoicePreferences: Codable, Equatable, Sendable {
    var model: String = Self.defaultModel
    var voice: String = Self.defaultVoice
    var apiKey: String = ""

    static let defaultModel = "gpt-realtime-2.1-mini"
    static let defaultVoice = "marin"

    static let models: [(id: String, title: String)] = [
        ("gpt-realtime-2.1", "gpt-realtime-2.1 (best quality)"),
        ("gpt-realtime-2.1-mini", "gpt-realtime-2.1-mini (faster)"),
    ]

    static let voices: [String] = [
        "marin", "cedar", "coral", "alloy", "ash", "ballad",
        "echo", "fable", "nova", "onyx", "sage", "shimmer", "verse",
    ]

    static var directoryURL: URL {
        let base = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first
            ?? URL(fileURLWithPath: NSHomeDirectory()).appendingPathComponent("Library/Application Support")
        return base.appendingPathComponent("OpenDive/openai", isDirectory: true)
    }

    static var fileURL: URL { directoryURL.appendingPathComponent("voice.json") }

    static func load() -> OpenAIVoicePreferences {
        guard let data = try? Data(contentsOf: fileURL),
              let decoded = try? JSONDecoder().decode(OpenAIVoicePreferences.self, from: data) else {
            return OpenAIVoicePreferences()
        }
        return decoded
    }

    @discardableResult
    static func save(_ preferences: OpenAIVoicePreferences) -> Bool {
        do {
            let fileManager = FileManager.default
            try fileManager.createDirectory(at: directoryURL, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
            try fileManager.setAttributes([.posixPermissions: 0o700], ofItemAtPath: directoryURL.path)
            let encoder = JSONEncoder()
            encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
            let data = try encoder.encode(preferences)
            try data.write(to: fileURL, options: [.atomic])
            try fileManager.setAttributes([.posixPermissions: 0o600], ofItemAtPath: fileURL.path)
            return true
        } catch {
            return false
        }
    }
}
