import CoreGraphics
import Foundation

/// macOS virtual key codes (the `kVK_` constants of the Carbon headers) for OpenDive's key names.
public enum KeyCodes {
    public static let modifiers: [String: (code: UInt16, flag: CGEventFlags)] = [
        "cmd": (55, .maskCommand),
        "shift": (56, .maskShift),
        "option": (58, .maskAlternate),
        "ctrl": (59, .maskControl),
        "fn": (63, .maskSecondaryFn),
    ]

    public static let named: [String: UInt16] = [
        "return": 36, "tab": 48, "space": 49, "delete": 51, "escape": 53, "forward_delete": 117,
        "home": 115, "end": 119, "page_up": 116, "page_down": 121,
        "left": 123, "right": 124, "down": 125, "up": 126,
        "f1": 122, "f2": 120, "f3": 99, "f4": 118, "f5": 96, "f6": 97,
        "f7": 98, "f8": 100, "f9": 101, "f10": 109, "f11": 103, "f12": 111,
    ]

    /// Character keys on the US (ANSI) layout. The app replaces these with the codes of the
    /// user's current layout so that, say, cmd-z is undo on a French keyboard too.
    public static let usCharacters: [String: UInt16] = [
        "a": 0, "s": 1, "d": 2, "f": 3, "h": 4, "g": 5, "z": 6, "x": 7, "c": 8, "v": 9,
        "b": 11, "q": 12, "w": 13, "e": 14, "r": 15, "y": 16, "t": 17,
        "1": 18, "2": 19, "3": 20, "4": 21, "6": 22, "5": 23, "=": 24, "9": 25, "7": 26,
        "-": 27, "8": 28, "0": 29, "]": 30, "o": 31, "u": 32, "[": 33, "i": 34, "p": 35,
        "l": 37, "j": 38, "'": 39, "k": 40, ";": 41, "\\": 42, ",": 43, "/": 44,
        "n": 45, "m": 46, ".": 47, "`": 50,
    ]

    /// Flags a hardware keyboard always sets for a key, whatever modifiers are held.
    static func intrinsicFlags(_ name: String) -> CGEventFlags {
        switch name {
        case "left", "right", "up", "down":
            return [.maskNumericPad, .maskSecondaryFn]
        case "home", "end", "page_up", "page_down", "forward_delete",
             "f1", "f2", "f3", "f4", "f5", "f6", "f7", "f8", "f9", "f10", "f11", "f12":
            return .maskSecondaryFn
        default:
            return []
        }
    }
}

/// A `press_keys` chord as the exact sequence of key-down and key-up events to post: modifiers
/// go down in the order given, then the other keys, and everything comes up in reverse.
public struct KeyChord: Equatable, Sendable {
    public struct Stroke: Equatable, Sendable {
        public let keyCode: UInt16
        public let isDown: Bool
        public let flags: CGEventFlags

        public init(keyCode: UInt16, isDown: Bool, flags: CGEventFlags) {
            self.keyCode = keyCode
            self.isDown = isDown
            self.flags = flags
        }
    }

    public let strokes: [Stroke]

    /// - Parameter characterKeyCodes: key codes for character keys on the current layout;
    ///   characters it lacks fall back to the US layout.
    public init(_ names: [String], characterKeyCodes: [String: UInt16] = KeyCodes.usCharacters) throws {
        var modifiers: [(code: UInt16, flag: CGEventFlags)] = []
        var keys: [(code: UInt16, flags: CGEventFlags)] = []
        var seen = Set<String>()
        for raw in names {
            guard let name = KeyNames.canonical(raw) else {
                throw ToolError("press_keys: unknown key \"\(raw)\"")
            }
            guard seen.insert(name).inserted else { continue }
            if let modifier = KeyCodes.modifiers[name] {
                modifiers.append(modifier)
            } else if let code = KeyCodes.named[name] ?? characterKeyCodes[name] ?? KeyCodes.usCharacters[name] {
                keys.append((code, KeyCodes.intrinsicFlags(name)))
            } else {
                throw ToolError("press_keys: unknown key \"\(raw)\"")
            }
        }
        guard !modifiers.isEmpty || !keys.isEmpty else {
            throw ToolError("press_keys: keys is empty; give at least one key, e.g. [\"return\"]")
        }

        var strokes: [Stroke] = []
        var held: CGEventFlags = []
        for modifier in modifiers {
            held.insert(modifier.flag)
            strokes.append(Stroke(keyCode: modifier.code, isDown: true, flags: held))
        }
        for key in keys {
            strokes.append(Stroke(keyCode: key.code, isDown: true, flags: held.union(key.flags)))
        }
        for key in keys.reversed() {
            strokes.append(Stroke(keyCode: key.code, isDown: false, flags: held.union(key.flags)))
        }
        for modifier in modifiers.reversed() {
            held.remove(modifier.flag)
            strokes.append(Stroke(keyCode: modifier.code, isDown: false, flags: held))
        }
        self.strokes = strokes
    }

    /// Key-ups for every key still down after the first `count` strokes were posted, so a chord
    /// interrupted half-way never leaves a key or modifier stuck.
    public func releaseStrokes(afterPosting count: Int) -> [Stroke] {
        guard count > 0, count < strokes.count else { return [] }
        var down: [Stroke] = []
        for stroke in strokes.prefix(count) {
            if stroke.isDown {
                down.append(stroke)
            } else {
                down.removeAll { $0.keyCode == stroke.keyCode }
            }
        }
        let modifierFlags = Dictionary(uniqueKeysWithValues: KeyCodes.modifiers.values.map { ($0.code, $0.flag) })
        var held = down.reduce(into: CGEventFlags()) { flags, stroke in
            if let flag = modifierFlags[stroke.keyCode] { flags.insert(flag) }
        }
        return down.reversed().map { stroke in
            if let flag = modifierFlags[stroke.keyCode] {
                held.remove(flag)
                return Stroke(keyCode: stroke.keyCode, isDown: false, flags: held)
            }
            return Stroke(keyCode: stroke.keyCode, isDown: false, flags: stroke.flags)
        }
    }
}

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
