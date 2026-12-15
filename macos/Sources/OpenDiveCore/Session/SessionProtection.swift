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

    private static let navigation: Set<String> = [
        "tab", "shift+tab", "escape", "return", "up", "down", "left", "right",
        "home", "end", "page_up", "page_down", "cmd+f", "cmd+l", "cmd+a", "cmd+c",
    ]

    public static func requiresEditableFocus(_ action: ComputerAction) -> Bool {
        switch action {
        case .typeText: return true
        case .pressKeys(let keys):
            return keys.count == 1 && (KeyNames.characters.contains(keys[0]) ||
                ["space", "delete", "forward_delete"].contains(keys[0]))
        default: return false
        }
    }

    public static func isRestricted(_ action: ComputerAction) -> Bool {
        switch action {
        case .typeText(let text):
            return text.contains(where: { $0.isNewline || $0 == "\t" })
        case .pressKeys(let keys):
            return !requiresEditableFocus(action) && !navigation.contains(keys.joined(separator: "+"))
        case let .drag(x, y, toX, toY):
            return hypot(x - toX, y - toY) < 2
        case .openURL(let url):
            return !["https", "http"].contains(url.scheme?.lowercased() ?? "") ||
                url.host == nil || url.user != nil || url.password != nil
        default:
            return false
        }
    }

    public static func meter(input: Double, playback: Double?) -> Double {
        let peak = max(input.isFinite ? input : -100, playback ?? -100)
        return min(1, max(0, (peak + 52) / 46))
    }
}

public struct ApprovalTarget: Equatable, Sendable {
    private let x: Double
    private let y: Double
    private let label: String

    public init(x: Double, y: Double, label: String) {
        self.x = x
        self.y = y
        self.label = label
    }

    public func matches(_ question: String) -> Bool {
        let text = question.lowercased().trimmingCharacters(in: .whitespacesAndNewlines)
        let words = Set(text.split { !$0.isLetter }.map(String.init))
        guard text.hasSuffix("?") || text.hasSuffix("？"),
              words.isDisjoint(with: ["not", "never", "don", "cancel", "avoid"]),
              !["不", "别", "取消"].contains(where: text.contains),
              SessionProtection.hasLeadingAction(label) else { return false }
        let actions = SessionProtection.actions.filter { verbs in
            verbs.contains { $0.utf8.allSatisfy { $0 < 128 } ? words.contains($0) : text.contains($0) }
        }
        guard actions.count == 1 else { return false }
        let title = label.lowercased().trimmingCharacters(in: .whitespacesAndNewlines)
        return actions[0].contains(where: title.hasPrefix)
    }
}

public struct SpokenApproval {
    private var askedAt: TimeInterval?

    public init() {}

    public mutating func asked(_ question: String, at time: TimeInterval) {
        let text = question.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        let words = text.split { !$0.isLetter }
        let sensitive = words.contains { SessionProtection.hasLeadingAction(String($0)) } ||
            ["发送", "删除", "付款", "购买", "分享", "提交", "发布", "转账"].contains(where: text.contains)
        askedAt = sensitive && (text.hasSuffix("?") || text.hasSuffix("？")) ? time : nil
    }

    public mutating func answer(_ reply: String, at time: TimeInterval) -> Bool {
        defer { askedAt = nil }
        guard let askedAt, (0...30).contains(time - askedAt) else { return false }
        guard !reply.contains("?"), !reply.contains("？") else { return false }
        let text = reply.lowercased().trimmingCharacters(in: .whitespacesAndNewlines.union(.punctuationCharacters))
        return ["yes", "yes please", "go ahead", "confirmed", "确认", "可以", "好的", "好", "是", "是的"].contains(text)
    }
}
