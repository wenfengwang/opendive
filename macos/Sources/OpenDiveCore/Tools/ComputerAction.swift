import Foundation

public enum MouseButton: String, Sendable {
    case left, right
}

/// One thing the model asked to do on the Mac. Coordinates and sizes are on the 0–1000 grid over
/// the latest screen frame; `FrameGeometry` turns them into screen points.
public enum ComputerAction: Equatable, Sendable {
    case click(x: Double, y: Double, button: MouseButton, count: Int)
    case move(x: Double, y: Double)
    case drag(fromX: Double, fromY: Double, toX: Double, toY: Double)
    /// Scroll by `dx`/`dy` wheel lines at a point. Positive `dy` scrolls down (shows content further
    /// down the page); positive `dx` scrolls right.
    case scroll(x: Double, y: Double, dx: Double, dy: Double)
    case typeText(String)
    /// Keys pressed together as a chord, in canonical names (see `KeyNames`), e.g. `["cmd", "l"]`.
    case pressKeys([String])
    case openApp(String)
    case openURL(URL)
    /// Point at something on screen with an optional short label. Draws only; never touches the Mac.
    case point(x: Double, y: Double, label: String?)
    /// Circle an area centred on `x`,`y` with the given grid width and height. Draws only.
    case circle(x: Double, y: Double, width: Double, height: Double, label: String?)
    case clearMarks
    case wait(milliseconds: Int)

    /// Whether the action can change what is on the computer. Pointing, drawing marks, waiting and
    /// moving the pointer cannot; everything else can, so a fresh frame is needed afterwards.
    public var changesTheComputer: Bool {
        switch self {
        case .move, .point, .circle, .clearMarks, .wait:
            return false
        case .click, .drag, .scroll, .typeText, .pressKeys, .openApp, .openURL:
            return true
        }
    }
}

/// Canonical key names accepted by `ComputerAction.pressKeys`.
public enum KeyNames {
    public static let modifiers: Set<String> = ["cmd", "shift", "option", "ctrl", "fn"]

    public static let named: Set<String> = [
        "return", "tab", "space", "delete", "forward_delete", "escape",
        "up", "down", "left", "right", "home", "end", "page_up", "page_down",
        "f1", "f2", "f3", "f4", "f5", "f6", "f7", "f8", "f9", "f10", "f11", "f12",
    ]

    /// Single characters on a US keyboard, lowercase.
    public static let characters: Set<String> = Set(
        "abcdefghijklmnopqrstuvwxyz0123456789`-=[]\\;',./".map { String($0) }
    )

    private static let synonyms: [String: String] = [
        "command": "cmd", "⌘": "cmd", "meta": "cmd", "super": "cmd", "win": "cmd", "windows": "cmd",
        "control": "ctrl", "⌃": "ctrl", "ctl": "ctrl",
        "alt": "option", "opt": "option", "⌥": "option",
        "⇧": "shift", "function": "fn",
        "enter": "return", "⏎": "return", "↩": "return",
        "esc": "escape", "backspace": "delete", "back_space": "delete", "⌫": "delete",
        "del": "forward_delete", "forwarddelete": "forward_delete", "⌦": "forward_delete",
        "spacebar": "space", " ": "space",
        "arrow_up": "up", "arrowup": "up", "up_arrow": "up", "↑": "up",
        "arrow_down": "down", "arrowdown": "down", "down_arrow": "down", "↓": "down",
        "arrow_left": "left", "arrowleft": "left", "left_arrow": "left", "←": "left",
        "arrow_right": "right", "arrowright": "right", "right_arrow": "right", "→": "right",
        "pageup": "page_up", "pgup": "page_up", "pagedown": "page_down", "pgdn": "page_down",
        "minus": "-", "equals": "=", "comma": ",", "period": ".", "slash": "/",
    ]

    /// The canonical name for a key, or nil when it is not a key OpenDive can press.
    public static func canonical(_ raw: String) -> String? {
        if raw == " " { return "space" }
        var key = raw.trimmingCharacters(in: .whitespaces).lowercased()
        if key.count > 1 {
            key = key.replacingOccurrences(of: " ", with: "_").replacingOccurrences(of: "-", with: "_")
        }
        key = synonyms[key] ?? key
        if modifiers.contains(key) || named.contains(key) || characters.contains(key) {
            return key
        }
        return nil
    }
}
