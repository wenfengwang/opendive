import Foundation

public struct LiveSpokenReply: Equatable, Sendable {
    public let commandID: String?
    public let text: String
    public let kind: String

    public init(commandID: String?, text: String, kind: String) {
        self.commandID = commandID
        self.text = text
        self.kind = kind
    }
}

public struct LiveSpeechExtractor: Sendable {
    private var seenCommandIDs = Set<String>()
    private var lastText: String?

    public init() {}

    public mutating func consume(_ event: LiveServerEvent) -> [LiveSpokenReply] {
        guard case .commands(let updates) = event else { return [] }
        var replies: [LiveSpokenReply] = []
        for update in updates {
            guard update.operation == .ready, let command = update.command else { continue }
            guard Self.isSpeechCommand(command.type) else { continue }
            if let id = update.commandID {
                guard seenCommandIDs.insert(id).inserted else { continue }
            }
            let text = (command.text ?? command.body ?? "")
                .trimmingCharacters(in: .whitespacesAndNewlines)
            guard !text.isEmpty else { continue }
            if update.commandID == nil, text == lastText { continue }
            lastText = text
            replies.append(LiveSpokenReply(commandID: update.commandID, text: text, kind: command.type))
        }
        return replies
    }

    public mutating func reset() {
        seenCommandIDs.removeAll()
        lastText = nil
    }

    private static func isSpeechCommand(_ type: String) -> Bool {
        type == "computer.label" || type == "label"
    }
}
