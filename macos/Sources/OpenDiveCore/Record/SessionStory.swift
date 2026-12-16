import Foundation

/// One line of a session told as a conversation: what the user said, what the assistant replied,
/// what it did, and what happened to the session.
public struct SessionStoryItem: Equatable, Sendable, Identifiable {
    public enum Kind: Equatable, Sendable {
        case user(text: String, audio: String?)
        case assistant(text: String)
        case activity(text: String, picture: String?, problem: Bool)
        case note(text: String)
    }

    public let id: Int
    public let ms: Int
    public let kind: Kind

    public var text: String {
        switch kind {
        case .user(let text, _), .assistant(let text), .activity(let text, _, _), .note(let text): text
        }
    }
}

/// Tells a session record as a conversation for people rather than developers. Each utterance is
/// placed where it ended, repeated actions are grouped, and each group that changed the screen
/// shows the first saved picture after it.
public enum SessionStory {
    public static func items(_ events: [SessionEvent], pictures: [Int] = []) -> [SessionStoryItem] {
        let transcripts = Dictionary(
            events.filter { $0.kind == SessionEventKind.userTranscript }.compactMap { event in
                event.meta["utterance"]?.doubleValue.map { (Int($0), event) }
            },
            uniquingKeysWith: { first, _ in first }
        )
        let pictures = pictures.sorted()
        var items: [SessionStoryItem] = []
        var group: [SessionEvent] = []
        var takeovers = 0

        func flush() {
            guard let first = group.first, let last = group.last else { return }
            let problem = first.meta["status"]?.stringValue != "succeeded"
            let action = first.meta["action"]?.stringValue ?? ""
            let picture = problem || unpictured.contains(action)
                ? nil
                : pictures.first { $0 > last.ms }.map { String(format: "frames/%08d.jpg", $0) }
            items.append(SessionStoryItem(id: first.seq, ms: first.ms, kind: .activity(text: describe(group), picture: picture, problem: problem)))
            group = []
        }

        func add(_ event: SessionEvent, _ kind: SessionStoryItem.Kind) {
            flush()
            takeovers = 0
            items.append(SessionStoryItem(id: event.seq, ms: event.ms, kind: kind))
        }

        for event in events {
            switch event.kind {
            case SessionEventKind.userSpeechEnded:
                let transcript = event.meta["utterance"]?.doubleValue.flatMap { transcripts[Int($0)] }
                add(event, .user(text: said(transcript), audio: transcript?.meta["audio"]?.stringValue))
            case SessionEventKind.assistantReply:
                add(event, .assistant(text: event.content?["text"]?.stringValue ?? "(not recorded)"))
            case SessionEventKind.actionFinished:
                guard let action = event.meta["action"]?.stringValue, !hidden.contains(action) else { continue }
                if let last = group.last, !sameGroup(last, event) { flush() }
                group.append(event)
            case SessionEventKind.serverEvent:
                guard let raw = event.content?["event"]?.objectValue,
                      raw["type"]?.stringValue == "computer.safety.finished",
                      let notice = LiveSafetyReview.notice(outcome: raw["outcome"]?.stringValue, explanation: raw["explanation"]?.stringValue)
                else { continue }
                add(event, .activity(text: notice, picture: nil, problem: true))
            case SessionEventKind.takeoverBegan:
                if takeovers > 0, group.isEmpty, let last = items.popLast() {
                    takeovers += 1
                    items.append(SessionStoryItem(id: last.id, ms: last.ms, kind: .note(text: "You took control \(takeovers) times")))
                } else {
                    add(event, .note(text: "You took control"))
                    takeovers = 1
                }
            case SessionEventKind.takeoverEnded:
                if takeovers == 0 || !group.isEmpty { add(event, .note(text: "You let go")) }
            case SessionEventKind.serviceError:
                add(event, .note(text: "Service error: " + (event.meta["message"]?.stringValue ?? "unknown")))
            case SessionEventKind.sessionEnded:
                let message = event.meta["message"]?.stringValue
                add(event, .note(text: message.map { "Session ended: " + $0 } ?? "Session ended"))
            default:
                break
            }
        }
        flush()
        return items
    }

    private static let hidden: Set<String> = ["computer.label", "label", "sleep"]
    private static let unpictured: Set<String> = ["computer.clear", "move", "hold", "release"]

    private static func said(_ transcript: SessionEvent?) -> String {
        guard let transcript else { return "(no transcript)" }
        if transcript.meta["error"] != nil { return "(transcription failed)" }
        return transcript.content?["text"]?.stringValue ?? "(not recorded)"
    }

    private static func sameGroup(_ a: SessionEvent, _ b: SessionEvent) -> Bool {
        ["action", "status", "code"].allSatisfy { a.meta[$0] == b.meta[$0] }
            && a.meta["action"]?.stringValue != "text"
    }

    private static func describe(_ group: [SessionEvent]) -> String {
        guard let first = group.first else { return "" }
        let action = first.meta["action"]?.stringValue ?? "?"
        let count = group.count
        let phrase = phrase(action, group, count: count)
        guard first.meta["status"]?.stringValue != "succeeded" else { return phrase.past }
        return "Couldn't \(phrase.base): \(reason(first.meta["code"]?.stringValue))"
    }

    private static func phrase(_ action: String, _ group: [SessionEvent], count: Int) -> (past: String, base: String) {
        let first = group[0]
        func times(_ word: String) -> String { count == 1 ? word : "\(word) \(count) times" }
        func plural(_ one: String, _ many: String) -> String { count == 1 ? "a \(one)" : "\(count) \(many)" }
        switch action {
        case "computer.line": return ("Drew " + plural("line", "lines"), "draw " + plural("line", "lines"))
        case "computer.rect": return ("Drew " + plural("rectangle", "rectangles"), "draw " + plural("rectangle", "rectangles"))
        case "computer.fill": return ("Filled " + plural("area", "areas"), "fill " + plural("area", "areas"))
        case "computer.clear": return ("Cleared the drawings", "clear the drawings")
        case "move": return (times("Moved the pointer"), "move the pointer")
        case "click":
            let button = first.meta["button"]?.stringValue
            let clicks = Int(first.meta["count"]?.doubleValue ?? 1)
            let verb = clicks == 2 ? "Double-clicked" : (button == "right" ? "Right-clicked" : "Clicked")
            return (count == 1 ? verb : "\(verb) \(count) times", verb == "Clicked" ? "click" : verb.lowercased().replacingOccurrences(of: "ed", with: ""))
        case "drag": return (times("Dragged"), "drag")
        case "scroll": return (times("Scrolled"), "scroll")
        case "text":
            if let text = first.content?["text"]?.stringValue { return ("Typed “\(text)”", "type “\(text)”") }
            let characters = Int(first.meta["characters"]?.doubleValue ?? 0)
            return ("Typed \(characters) characters", "type \(characters) characters")
        case "press":
            let keys = group.map { event -> String in
                let key = event.meta["key"]?.stringValue ?? event.content?["character"]?.stringValue ?? "a key"
                let name = arrows[key] ?? key
                return event.meta["modifiers"]?.stringValue.map { "\($0)+\(name)" } ?? name
            }
            let shown = keys.count > 12 ? keys.prefix(12).joined(separator: " ") + " … (\(keys.count) keys)" : keys.joined(separator: " ")
            return ("Pressed " + shown, "press " + shown)
        case "hotkey":
            let keys = first.meta["keys"]?.stringValue ?? "a shortcut"
            return (times("Pressed \(keys)"), "press \(keys)")
        case "hold": return ("Held " + (first.meta["key"]?.stringValue ?? "a key"), "hold " + (first.meta["key"]?.stringValue ?? "a key"))
        case "release": return ("Let go of held keys and buttons", "let go of held keys and buttons")
        case "unsupported":
            let type = first.meta["type"]?.stringValue ?? "a command"
            return (times("Ran \(type)"), "run \(type)")
        default: return (times(action), action)
        }
    }

    private static let arrows = ["up": "↑", "down": "↓", "left": "←", "right": "→"]

    private static func reason(_ code: String?) -> String {
        switch code {
        case "user_input": "you were using the mouse or keyboard"
        case "stale_context": "the screen had changed"
        case "cancelled": "the service cancelled it"
        case "opendive_frontmost": "OpenDive was in front"
        case "opendive_window": "an OpenDive window was in the way"
        case "secure_field": "it was a password field"
        case "sensitive_control": "it needed your confirmation"
        case "destination_changed": "the focused field changed"
        case "no_frame": "there was no screen picture yet"
        case "invalid_command": "the command was malformed"
        case "unsupported": "OpenDive can't do that yet"
        case "accessibility_missing": "Accessibility permission is off"
        case "not_confirmed": "it wasn't confirmed"
        default: code ?? "unknown reason"
        }
    }
}
