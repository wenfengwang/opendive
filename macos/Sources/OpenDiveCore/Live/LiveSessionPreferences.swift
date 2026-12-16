import Foundation

/// Whether the assistant talks while it works or stays quiet.
public enum LiveSpeakingMode: String, Codable, CaseIterable, Sendable {
    /// Replies are read aloud, with a short word when a task starts and when it is done.
    case proactive
    /// Replies are shown, not read aloud, and only sent when the user must answer or something failed.
    case silent
}

/// Settings that apply when a live session starts. Kept private to this Mac.
public struct LiveSessionPreferences: Codable, Equatable, Sendable {
    public var speakingMode: LiveSpeakingMode = .proactive
    /// Saves each session's timeline with what was said, shown and done. When off, only timings
    /// and states are kept.
    public var recordsSessions = true

    /// Fixed for now; a setting can choose it later.
    public var confirmationMode: LiveConfirmationMode { .autoApprove }

    public init() {}

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        let mode = try? container.decodeIfPresent(String.self, forKey: .speakingMode)
        speakingMode = mode.flatMap(LiveSpeakingMode.init(rawValue:)) ?? .proactive
        recordsSessions = (try? container.decodeIfPresent(Bool.self, forKey: .recordsSessions)) ?? true
    }

    private enum CodingKeys: String, CodingKey {
        case speakingMode
        case recordsSessions
    }

    public static var defaultFileURL: URL {
        let base = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first
            ?? URL(fileURLWithPath: NSHomeDirectory()).appendingPathComponent("Library/Application Support")
        return base.appendingPathComponent("OpenDive/live/preferences.json")
    }

    public static func load(from url: URL = defaultFileURL) -> LiveSessionPreferences {
        guard let data = try? Data(contentsOf: url),
              let decoded = try? JSONDecoder().decode(LiveSessionPreferences.self, from: data) else {
            return LiveSessionPreferences()
        }
        return decoded
    }

    @discardableResult
    public static func save(_ preferences: LiveSessionPreferences, to url: URL = defaultFileURL) -> Bool {
        do {
            let fileManager = FileManager.default
            let directory = url.deletingLastPathComponent()
            try fileManager.createDirectory(at: directory, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
            try fileManager.setAttributes([.posixPermissions: 0o700], ofItemAtPath: directory.path)
            let encoder = JSONEncoder()
            encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
            try encoder.encode(preferences).write(to: url, options: [.atomic])
            try fileManager.setAttributes([.posixPermissions: 0o600], ofItemAtPath: url.path)
            return true
        } catch {
            return false
        }
    }
}
