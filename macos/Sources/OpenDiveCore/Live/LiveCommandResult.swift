import Foundation

public enum LiveCommandStatus: String, Sendable {
    case succeeded, failed, skipped, interrupted
}

/// What happened to one service command, reported back so the service stops waiting for it.
///
/// The service holds at most about 128 commands awaiting results and then refuses to send more.
/// Every issued command must be answered exactly once: `succeeded` carries no other field, and
/// every other status requires a `code` of lowercase letters, digits, `_` or `-`.
public struct LiveCommandResult: Equatable, Sendable {
    public let commandID: String
    public let status: LiveCommandStatus
    public let code: String?

    public init(commandID: String, status: LiveCommandStatus, code: String?) {
        self.commandID = commandID
        self.status = status
        self.code = status == .succeeded ? nil : (code ?? "failed")
    }

    public init(commandID: String, result: LiveInputResult) {
        let (status, code): (LiveCommandStatus, String?) = switch result {
        case .done: (.succeeded, nil)
        case .interrupted: (.interrupted, "user_input")
        case .skipped(.userInControl): (.skipped, "user_input")
        case .skipped(.staleFrame): (.skipped, "stale_context")
        case .skipped(.cancelledByService): (.skipped, "cancelled")
        case .blocked(let block): (.failed, Self.code(for: block))
        }
        self.init(commandID: commandID, status: status, code: code)
    }

    /// A result for a command the input executor never runs.
    public init(commandID: String, notExecuted type: String) {
        let (status, code): (LiveCommandStatus, String?) = switch type {
        case "computer.label", "label", "computer.clear", "computer.cancelConfirmation", "computer.cancel_confirmation":
            (.succeeded, nil)
        case "computer.confirm":
            (.skipped, "not_confirmed")
        default:
            (.failed, "unsupported")
        }
        self.init(commandID: commandID, status: status, code: code)
    }

    /// How the result appears in a session record.
    public var recordMeta: [String: LiveJSON] {
        var meta: [String: LiveJSON] = ["command_id": .string(commandID), "status": .string(status.rawValue)]
        if let code { meta["code"] = .string(code) }
        return meta
    }

    var jsonObject: [String: Any] {
        var object: [String: Any] = ["command_id": commandID, "status": status.rawValue]
        if let code { object["code"] = code }
        return object
    }

    private static func code(for block: LiveInputBlock) -> String {
        switch block {
        case .openDiveIsFrontmost: "opendive_frontmost"
        case .ownWindow: "opendive_window"
        case .secureField: "secure_field"
        case .sensitiveControl: "sensitive_control"
        case .destinationChanged: "destination_changed"
        case .noFrame: "no_frame"
        case .unknownKey: "invalid_command"
        case .unsupported: "unsupported"
        case .accessibilityMissing: "accessibility_missing"
        }
    }
}
