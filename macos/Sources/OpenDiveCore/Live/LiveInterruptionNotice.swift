import Foundation

/// Decides when to tell the model that the user's mouse or keyboard use stopped its commands.
///
/// The notice is sent once, when the user lets go, and only if a command was skipped or
/// interrupted because the user was in control since the last release.
public struct LiveInterruptionNotice: Sendable {
    public static let text = "The user just used the mouse or keyboard; commands sent during that time were not run. Look at the current picture before acting."

    private var skipped = false

    public init() {}

    public mutating func observe(_ result: LiveCommandResult) {
        if result.code == "user_input" { skipped = true }
    }

    /// The message to send now that the user let go, or nil when nothing was skipped.
    public mutating func userReleasedControl() -> String? {
        defer { skipped = false }
        return skipped ? Self.text : nil
    }

    public mutating func reset() {
        skipped = false
    }
}
