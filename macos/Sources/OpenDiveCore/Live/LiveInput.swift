import CoreGraphics
import Foundation

/// Why an input action was refused before it touched the Mac.
public enum LiveInputBlock: Error, Equatable, Sendable {
    case openDiveIsFrontmost
    case ownWindow
    case secureField
    case sensitiveControl
    case destinationChanged
    case noFrame
    case unknownKey(String)
    case unsupported(String)
    case accessibilityMissing
}

/// Why a command was not run at all.
public enum LiveSkipReason: Equatable, Sendable {
    case userInControl
    case staleFrame
    case cancelledByService
}

/// What happened to one command.
public enum LiveInputResult: Equatable, Sendable {
    case done(String)
    case blocked(LiveInputBlock)
    case interrupted
    case skipped(LiveSkipReason)
}

public enum LiveKeyboardDecision: Equatable, Sendable {
    /// Send the input. When `trackFocusedElement` is true, stop if the focused element changes;
    /// otherwise stop only if the frontmost app changes.
    case allow(trackFocusedElement: Bool)
    case block(LiveInputBlock)
}

/// Keyboard input goes to a destination, the frontmost app and its focused element if any. It is
/// never sent to OpenDive itself, and text is never typed into a password field.
public enum LiveKeyboardRules {
    public static func decide(
        typing: Bool,
        frontmostIsSelf: Bool,
        hasFocusedElement: Bool,
        focusedIsSecure: Bool
    ) -> LiveKeyboardDecision {
        if frontmostIsSelf { return .block(.openDiveIsFrontmost) }
        if typing, focusedIsSecure { return .block(.secureField) }
        return .allow(trackFocusedElement: hasFocusedElement)
    }
}

extension KeyCodes {
    /// The key code and intrinsic flags of a non-modifier key, for holding it down.
    public static func key(
        _ raw: String,
        characterKeyCodes: [String: UInt16] = KeyCodes.usCharacters
    ) -> (code: UInt16, flags: CGEventFlags)? {
        guard let name = KeyNames.canonical(raw), modifiers[name] == nil else { return nil }
        guard let code = named[name] ?? characterKeyCodes[name] ?? usCharacters[name] else { return nil }
        return (code, intrinsicFlags(name))
    }
}
