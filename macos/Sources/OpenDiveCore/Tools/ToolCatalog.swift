import Foundation

/// A tool call the model got wrong. The description is sent back to the model as the tool
/// result, so it says what was wrong and how to fix it, starting with the tool name.
public struct ToolError: Error, Equatable, CustomStringConvertible, LocalizedError {
    public let message: String

    public init(_ message: String) {
        self.message = message
    }

    public var description: String { message }
    public var errorDescription: String? { message }
}

/// The computer tools as Responses API function tools, and parsing of calls into `ComputerAction`s.
public enum ToolCatalog {
    static let gridNote = "on the 0-1000 grid over the latest screen image (0,0 top-left, 1000,1000 bottom-right)"
    static let defaultScrollAmount = 5.0
    static let maxScrollAmount = 50.0
    static let maxWaitMilliseconds = 10_000
    static let maxTextLength = 5_000

    // MARK: Definitions

    /// Responses API function tools: `{type: "function", name, description, parameters}`.
    public static var definitions: [[String: Any]] {
        [
            tool("click", "Left-click once at a spot on the screen, e.g. a button, link, field or menu item.",
                 point("the spot to click")),
            tool("double_click", "Double-click at a spot, e.g. to open a file or select a word.",
                 point("the spot to double-click")),
            tool("right_click", "Right-click at a spot to open its context menu.",
                 point("the spot to right-click")),
            tool("move_pointer", "Move the mouse pointer to a spot without clicking, e.g. to reveal a hover menu or tooltip.",
                 point("where to move the pointer")),
            tool("drag", "Press the mouse at one spot, drag to another and release. Use to move items, select a range or resize.",
                 object([
                     "from_x": coordinate("Start x"), "from_y": coordinate("Start y"),
                     "to_x": coordinate("End x"), "to_y": coordinate("End y"),
                 ], required: ["from_x", "from_y", "to_x", "to_y"])),
            tool("scroll", "Scroll the content under a spot. Use to see more of a page, list or document.",
                 object([
                     "x": coordinate("x of the area to scroll"), "y": coordinate("y of the area to scroll"),
                     "direction": ["type": "string", "enum": ["up", "down", "left", "right"],
                                   "description": "Which way to move through the content. down shows what is further down."],
                     "amount": ["type": "number",
                                "description": "How far, in mouse-wheel lines (1-50). Default 5, about a third of a screen."],
                 ], required: ["x", "y", "direction"])),
            tool("type_text", "Type text at the current keyboard focus, exactly as given. Click the field first if it is not focused. Use \\n for a new line.",
                 object(["text": ["type": "string", "description": "The exact text to type."]], required: ["text"])),
            tool("press_keys", "Press a key or a keyboard shortcut, all keys together. Examples: [\"return\"], [\"cmd\",\"l\"], [\"cmd\",\"shift\",\"t\"], [\"escape\"].",
                 object(["keys": [
                     "type": "array", "items": ["type": "string"],
                     "description": "Modifiers cmd, shift, option, ctrl, fn; named keys return, tab, space, delete, forward_delete, escape, up, down, left, right, home, end, page_up, page_down, f1-f12; or a single character like a or 1.",
                 ]], required: ["keys"])),
            tool("open_app", "Open or switch to a Mac app by name, e.g. Safari, Notes, Mail, System Settings.",
                 object(["name": ["type": "string", "description": "The app's name as shown in the Dock or Finder."]], required: ["name"])),
            tool("open_url", "Open a web address in the default browser.",
                 object(["url": ["type": "string", "description": "An http or https address, e.g. https://example.com."]], required: ["url"])),
            tool("point_at", "Point at something on screen so the user can see what you mean, with an optional short label. Only draws; does not click or change anything.",
                 object([
                     "x": coordinate("x of the thing to point at"), "y": coordinate("y of the thing to point at"),
                     "label": ["type": "string", "description": "Optional label of one to four words, in the user's language."],
                 ], required: ["x", "y"])),
            tool("circle", "Draw a circle around an area of the screen to show it to the user, with an optional short label. Only draws; does not click or change anything.",
                 object([
                     "x": coordinate("Centre x of the area"), "y": coordinate("Centre y of the area"),
                     "width": ["type": "number", "description": "Width of the area in grid units (1-1000)."],
                     "height": ["type": "number", "description": "Height of the area in grid units (1-1000)."],
                     "label": ["type": "string", "description": "Optional label of one to four words, in the user's language."],
                 ], required: ["x", "y", "width", "height"])),
            tool("clear_marks", "Remove every point and circle you have drawn. Marks also fade on their own.",
                 object([:], required: [])),
            tool("wait", "Wait a moment for something to finish, e.g. a page loading or an app opening. A fresh screen image follows actions anyway, so only wait when the screen is still changing.",
                 object(["milliseconds": ["type": "integer", "description": "How long to wait, 1-10000 ms."]], required: ["milliseconds"])),
        ]
    }

    private static func tool(_ name: String, _ description: String, _ parameters: [String: Any]) -> [String: Any] {
        ["type": "function", "name": name, "description": description, "parameters": parameters]
    }

    private static func object(_ properties: [String: Any], required: [String]) -> [String: Any] {
        ["type": "object", "properties": properties, "required": required, "additionalProperties": false]
    }

    private static func coordinate(_ what: String) -> [String: Any] {
        ["type": "number", "description": "\(what), \(gridNote)."]
    }

    private static func point(_ what: String) -> [String: Any] {
        object(["x": coordinate("x of \(what)"), "y": coordinate("y of \(what)")], required: ["x", "y"])
    }

    // MARK: Parsing

    /// Turns a model tool call into an action, or throws a `ToolError` that tells the model what to fix.
    public static func parse(name: String, argumentsJSON: String) throws -> ComputerAction {
        let args = Arguments(tool: name, values: try decode(argumentsJSON, tool: name))
        switch name {
        case "click":
            return .click(x: try args.coordinate("x"), y: try args.coordinate("y"), button: .left, count: 1)
        case "double_click":
            return .click(x: try args.coordinate("x"), y: try args.coordinate("y"), button: .left, count: 2)
        case "right_click":
            return .click(x: try args.coordinate("x"), y: try args.coordinate("y"), button: .right, count: 1)
        case "move_pointer":
            return .move(x: try args.coordinate("x"), y: try args.coordinate("y"))
        case "drag":
            return .drag(
                fromX: try args.coordinate("from_x"), fromY: try args.coordinate("from_y"),
                toX: try args.coordinate("to_x"), toY: try args.coordinate("to_y")
            )
        case "scroll":
            return try parseScroll(args)
        case "type_text":
            let text = try args.string("text", trim: false)
            guard text.count <= maxTextLength else {
                throw ToolError("type_text: text is too long (\(text.count) characters); type at most \(maxTextLength) at a time")
            }
            return .typeText(text)
        case "press_keys":
            return .pressKeys(try parseKeys(args))
        case "open_app":
            return .openApp(try args.string("name"))
        case "open_url":
            return .openURL(try parseURL(try args.string("url")))
        case "point_at":
            return .point(x: try args.coordinate("x"), y: try args.coordinate("y"), label: args.label())
        case "circle":
            return .circle(
                x: try args.coordinate("x"), y: try args.coordinate("y"),
                width: try args.size("width"), height: try args.size("height"),
                label: args.label()
            )
        case "clear_marks":
            return .clearMarks
        case "wait":
            let ms = try args.number("milliseconds")
            guard ms >= 1, ms <= Double(maxWaitMilliseconds) else {
                throw ToolError("wait: milliseconds must be from 1 to \(maxWaitMilliseconds) (got \(format(ms)))")
            }
            return .wait(milliseconds: Int(ms.rounded()))
        default:
            throw ToolError("\(name): no such tool. Available tools: \(toolNames.joined(separator: ", "))")
        }
    }

    static var toolNames: [String] {
        definitions.compactMap { $0["name"] as? String }
    }

    private static func decode(_ json: String, tool: String) throws -> [String: Any] {
        let trimmed = json.trimmingCharacters(in: .whitespacesAndNewlines)
        if trimmed.isEmpty { return [:] }
        let value: Any
        do {
            value = try JSONSerialization.jsonObject(with: Data(trimmed.utf8))
        } catch {
            throw ToolError("\(tool): arguments are not valid JSON; send a JSON object like {\"x\": 500, \"y\": 300}")
        }
        guard let object = value as? [String: Any] else {
            throw ToolError("\(tool): arguments must be a JSON object")
        }
        return object
    }

    private static func parseScroll(_ args: Arguments) throws -> ComputerAction {
        let x = try args.coordinate("x"), y = try args.coordinate("y")
        let direction = try args.string("direction").lowercased()
        var amount = defaultScrollAmount
        if args.has("amount") {
            amount = try args.number("amount")
            guard amount > 0, amount <= maxScrollAmount else {
                throw ToolError("scroll: amount must be from 1 to \(format(maxScrollAmount)) lines (got \(format(amount)))")
            }
        }
        switch direction {
        case "down": return .scroll(x: x, y: y, dx: 0, dy: amount)
        case "up": return .scroll(x: x, y: y, dx: 0, dy: -amount)
        case "right": return .scroll(x: x, y: y, dx: amount, dy: 0)
        case "left": return .scroll(x: x, y: y, dx: -amount, dy: 0)
        default:
            throw ToolError("scroll: direction must be up, down, left or right (got \"\(direction)\")")
        }
    }

    private static func parseKeys(_ args: Arguments) throws -> [String] {
        let raw: [String]
        switch args.values["keys"] {
        case let list as [Any]:
            raw = try list.map {
                guard let s = $0 as? String else { throw ToolError("press_keys: keys must be a list of key names") }
                return s
            }
        case let single as String:
            raw = [single]
        default:
            throw ToolError("press_keys: keys is required, a list like [\"cmd\", \"l\"]")
        }
        // Accept "cmd+l" style chords as well as separate entries; a lone "+" is the key itself.
        let parts = raw.flatMap { $0.count > 1 && $0.contains("+") ? $0.split(separator: "+").map(String.init) : [$0] }
        guard !parts.isEmpty else {
            throw ToolError("press_keys: keys is empty; give at least one key, e.g. [\"return\"]")
        }
        return try parts.map { part in
            guard let key = KeyNames.canonical(part) else {
                throw ToolError(
                    "press_keys: unknown key \"\(part)\". Use cmd, shift, option, ctrl, fn, return, tab, space, delete, forward_delete, escape, up, down, left, right, home, end, page_up, page_down, f1-f12 or a single character"
                )
            }
            return key
        }
    }

    private static func parseURL(_ raw: String) throws -> URL {
        var text = raw
        // "example.com" or "localhost:3000/x" means a web address without its scheme.
        let looksSchemeless = !text.contains("://")
            && (!text.contains(":") || text.range(of: #"^[^:/]+:\d"#, options: .regularExpression) != nil)
        if looksSchemeless { text = "https://" + text }
        guard let url = URL(string: text), let scheme = url.scheme?.lowercased() else {
            throw ToolError("open_url: \"\(raw)\" is not a valid web address")
        }
        guard scheme == "http" || scheme == "https" else {
            throw ToolError("open_url: only http and https web addresses can be opened (got \"\(scheme)\"); use open_app for apps")
        }
        guard let host = url.host, !host.isEmpty else {
            throw ToolError("open_url: \"\(raw)\" has no host; give a full address like https://example.com")
        }
        return url
    }

    static func format(_ value: Double) -> String {
        value == value.rounded() && abs(value) < 1e15 ? String(Int(value)) : String(value)
    }
}

/// Typed access to a tool call's JSON arguments with error messages for the model.
private struct Arguments {
    let tool: String
    let values: [String: Any]

    func has(_ key: String) -> Bool {
        values[key] != nil && !(values[key] is NSNull)
    }

    func number(_ key: String) throws -> Double {
        guard has(key) else {
            throw ToolError("\(tool): \(key) is required")
        }
        switch values[key] {
        case let n as NSNumber where CFGetTypeID(n) != CFBooleanGetTypeID() && n.doubleValue.isFinite:
            return n.doubleValue
        case let s as String:
            if let d = Double(s.trimmingCharacters(in: .whitespaces)), d.isFinite { return d }
        default:
            break
        }
        throw ToolError("\(tool): \(key) must be a number")
    }

    func coordinate(_ key: String) throws -> Double {
        let value = try number(key)
        guard value >= 0, value <= FrameGeometry.gridSize else {
            throw ToolError(
                "\(tool): \(key) must be from 0 to 1000 on the grid over the latest screen image (got \(ToolCatalog.format(value)))"
            )
        }
        return value
    }

    func size(_ key: String) throws -> Double {
        let value = try number(key)
        guard value > 0, value <= FrameGeometry.gridSize else {
            throw ToolError("\(tool): \(key) must be more than 0 and at most 1000 grid units (got \(ToolCatalog.format(value)))")
        }
        return value
    }

    func string(_ key: String, trim: Bool = true) throws -> String {
        guard let raw = values[key] as? String else {
            throw ToolError("\(tool): \(key) is required and must be a string")
        }
        let value = trim ? raw.trimmingCharacters(in: .whitespacesAndNewlines) : raw
        guard !value.isEmpty else {
            throw ToolError("\(tool): \(key) must not be empty")
        }
        return value
    }

    func label() -> String? {
        guard let raw = values["label"] as? String else { return nil }
        let value = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        return value.isEmpty ? nil : value
    }
}
