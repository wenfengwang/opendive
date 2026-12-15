import Foundation

/// How OpenDive's own mouse and keyboard events are told apart from the user's.
public enum SyntheticInput {
    /// Stamped into the event source user data of every event OpenDive posts ("OpenDive" in ASCII).
    /// The takeover monitor ignores events that carry it.
    public static let sourceUserData: Int64 = 0x4F70_656E_4469_7665

    /// The tool result while the user has the mouse or keyboard. The model reads it and waits.
    public static let pausedResult = "paused: the user is using the computer"

    /// Whether an input event came from the user's hardware rather than from OpenDive.
    public static func isPhysical(sourceUserData: Int64, sourceProcessID: Int64, ownProcessID: Int64) -> Bool {
        sourceUserData != Self.sourceUserData && sourceProcessID != ownProcessID
    }
}
