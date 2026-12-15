import Foundation

public struct ConfirmationKeys: Sendable {
    private var pending = false
    private var suppressRelease = false
    public private(set) var accepted = false

    public init() {}

    public mutating func begin() {
        pending = true
        accepted = false
    }

    public mutating func end() {
        pending = false
        accepted = false
    }

    public mutating func consumeTab(isDown: Bool, isRepeat: Bool) -> Bool {
        if !isDown {
            defer { suppressRelease = false }
            return suppressRelease
        }
        if isRepeat { return suppressRelease }
        guard pending else { return false }
        accepted = true
        pending = false
        suppressRelease = true
        return true
    }
}

public enum SessionProtection {
    fileprivate static let actions = [
        ["send", "发送"], ["publish", "发布"], ["post", "发帖"], ["share", "分享"],
        ["delete", "删除"], ["remove", "移除"], ["buy", "purchase", "购买"],
        ["pay", "付款", "支付", "确认付款"], ["submit", "提交"], ["order", "下单"],
        ["transfer", "转账"], ["checkout", "结账"], ["trash", "移到废纸篓"],
    ]

    // Match whole menu labels so e.g. “Empty Trash Settings” stays ordinary navigation.
    // These compounds can require a physical Tab, never authorize a spoken confirmation.
    private static let tabOnlyLabels: Set<String> = [
        "move to trash", "empty trash", "move to bin", "empty bin", "永久删除", "确认删除",
    ]

    public static func requiresCountdown(_ label: String) -> Bool {
        if hasLeadingAction(label) { return true }
        let trim = CharacterSet.whitespacesAndNewlines.union(CharacterSet(charactersIn: ".…?？"))
        return tabOnlyLabels.contains(label.trimmingCharacters(in: trim).lowercased())
    }

    fileprivate static func hasLeadingAction(_ label: String) -> Bool {
        let name = label.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        if name.hasPrefix("place order") { return true }
        return actions.joined().contains { verb in
            guard name.hasPrefix(verb) else { return false }
            return !verb.utf8.allSatisfy { $0 < 128 } || name.dropFirst(verb.count).first?.isLetter != true
        }
    }

    public static func requiresEditableFocus(_ action: ComputerAction) -> Bool {
        switch action {
        case .typeText: return true
        case .pressKeys(let keys):
            return keys.count == 1 && (KeyNames.characters.contains(keys[0]) ||
                ["space", "delete", "forward_delete"].contains(keys[0]))
        default: return false
        }
    }

    public static func meter(input: Double, playback: Double?) -> Double {
        let peak = max(input.isFinite ? input : -100, playback ?? -100)
        return min(1, max(0, (peak + 52) / 46))
    }
}
