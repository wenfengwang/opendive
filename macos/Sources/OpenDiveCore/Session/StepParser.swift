import Foundation

public enum SessionCommand: Equatable, Sendable {
    case action(ComputerAction)
    case confirm(milliseconds: Int, x: Double, y: Double)
    case cancelConfirmation
}

enum StepOutput: Equatable, Sendable {
    case command(SessionCommand, String)
    case waitUntil(TimeInterval)
    case speech(String)
    case invalid(String)
}

struct StepParser {
    private static let verbs: Set<String> = [
        "click", "double", "right", "move", "drag", "scroll", "type", "press", "open", "url",
        "point", "circle", "clear", "confirm", "wait",
    ]

    private var pending = ""
    private var speaking = false
    private var sentences = SentenceSplitter()
    private var invalid = false

    // Wait for a full line before emitting any action, including typing. Only a successful
    // response.completed can end the last line without a newline.
    mutating func append(_ delta: String) -> [StepOutput] {
        guard !invalid else { return [] }
        var output: [StepOutput] = []
        let parts = delta.split(omittingEmptySubsequences: false, whereSeparator: \.isNewline)
        for (index, part) in parts.enumerated() {
            if index != 0 {
                output += finish()
                if invalid { break }
            }
            if !speaking {
                pending += part
                if pending.utf8.count > 32_768 {
                    invalid = true
                    output.append(.invalid("line too long"))
                    break
                }
                let text = pending.drop(while: \.isWhitespace)
                if text.hasPrefix("~~~") || text.hasPrefix("\u{60}\u{60}\u{60}") {
                    output.append(.invalid("code block"))
                    invalid = true
                    break
                }
                if ["~", "~~", "\u{60}", "\u{60}\u{60}"].contains(String(text)) { continue }
                let token = String(text.prefix(while: { !$0.isWhitespace }))
                if token.isEmpty || Self.verbs.contains(token) ||
                    (token.count == text.count && Self.verbs.contains(where: { $0.hasPrefix(token) })) {
                    continue
                }
                speaking = true
                output += sentences.append(pending).map(StepOutput.speech)
                pending = ""
            } else {
                output += sentences.append(String(part)).map(StepOutput.speech)
            }
        }
        return output
    }

    mutating func finish() -> [StepOutput] {
        guard !invalid else { return [] }
        if speaking {
            speaking = false
            return sentences.finish().map(StepOutput.speech)
        }
        let line = pending.trimmingCharacters(in: .whitespaces)
        pending = ""
        guard !line.isEmpty else { return [] }
        let verb = String(line.prefix(while: { !$0.isWhitespace }))
        let args = line.dropFirst(verb.count).drop(while: \.isWhitespace)
        if let output = Self.decode(verb, args: args, line: line) { return [output] }
        if args.first?.isLetter == true, let last = args.last, ".!?。！？".contains(last),
           !args.contains(where: \.isNumber), !args.contains("\"") {
            return (sentences.append(line) + sentences.finish()).map(StepOutput.speech)
        }
        invalid = true
        return [.invalid(verb)]
    }

    private static func decode(_ verb: String, args: Substring, line: String) -> StepOutput? {
        func action(_ value: ComputerAction) -> StepOutput { .command(.action(value), line) }
        let fields = args.split(whereSeparator: \.isWhitespace)
        func number(_ index: Int, range: ClosedRange<Double> = 0...FrameGeometry.gridSize) -> Double? {
            guard fields.indices.contains(index) else { return nil }
            let text = fields[index]
            guard text.last?.isNumber == true, text.allSatisfy({ $0.isNumber || $0 == "." || $0 == "-" }),
                  let value = Double(text), value.isFinite, range.contains(value) else { return nil }
            return value
        }
        func quoted(_ start: Int) -> String? {
            guard fields.indices.contains(start), fields[start].first == "\"" else { return nil }
            let rest = args[fields[start].startIndex...]
            guard let text = try? JSONDecoder().decode(String.self, from: Data(rest.utf8)),
                  !text.isEmpty, text.count <= ToolCatalog.maxTextLength, !text.contains("\0") else { return nil }
            return text
        }

        switch verb {
        case "clear" where fields.isEmpty:
            return action(.clearMarks)
        case "type":
            guard let text = quoted(0) else { return nil }
            return action(.typeText(text))
        case "open":
            guard let app = quoted(0)?.trimmingCharacters(in: .whitespaces), !app.isEmpty,
                  !app.contains("/"), !app.contains(where: \.isNewline) else { return nil }
            return action(.openApp(app))
        case "url":
            guard let address = quoted(0), let url = URL(string: address),
                  ["http", "https"].contains(url.scheme?.lowercased()), url.host?.isEmpty == false,
                  url.user == nil, url.password == nil else { return nil }
            return action(.openURL(url))
        case "press":
            guard fields.count == 1 else { return nil }
            let parts = args.split(separator: "+", omittingEmptySubsequences: false)
            let keys = parts.compactMap { KeyNames.canonical(String($0)) }
            guard keys.count == parts.count, Set(keys).count == keys.count,
                  keys.dropLast().allSatisfy(KeyNames.modifiers.contains) else { return nil }
            return action(.pressKeys(keys))
        case "wait":
            if fields.count == 2, fields[0] == "until", let time = number(1, range: 0...Double.greatestFiniteMagnitude) {
                return .waitUntil(time)
            }
            guard fields.count == 1, let ms = Int(args), (1...ToolCatalog.maxWaitMilliseconds).contains(ms) else { return nil }
            return action(.wait(milliseconds: ms))
        case "confirm":
            if args == "cancel" { return .command(.cancelConfirmation, line) }
            guard fields.count == 3, let ms = Int(fields[0]), (3000...10_000).contains(ms),
                  let x = number(1), let y = number(2) else { return nil }
            return .command(.confirm(milliseconds: ms, x: x, y: y), line)
        default:
            break
        }

        guard let x = number(0), let y = number(1) else { return nil }
        switch verb {
        case "click", "double", "right":
            guard fields.count == 2 else { return nil }
            return action(.click(x: x, y: y, button: verb == "right" ? .right : .left, count: verb == "double" ? 2 : 1))
        case "move" where fields.count == 2:
            return action(.move(x: x, y: y))
        case "drag" where fields.count == 4:
            guard let toX = number(2), let toY = number(3) else { return nil }
            return action(.drag(fromX: x, fromY: y, toX: toX, toY: toY))
        case "scroll" where fields.count == 4:
            let limits = -ToolCatalog.maxScrollAmount...ToolCatalog.maxScrollAmount
            guard let dx = number(2, range: limits), let dy = number(3, range: limits), dx != 0 || dy != 0 else { return nil }
            return action(.scroll(x: x, y: y, dx: dx, dy: dy))
        case "point":
            let label = quoted(2)
            guard fields.count == 2 || label != nil else { return nil }
            return action(.point(x: x, y: y, label: label))
        case "circle":
            guard let w = number(2), let h = number(3), w > 0, h > 0 else { return nil }
            let label = quoted(4)
            guard fields.count == 4 || label != nil else { return nil }
            return action(.circle(x: x, y: y, width: w, height: h, label: label))
        default:
            return nil
        }
    }
}
