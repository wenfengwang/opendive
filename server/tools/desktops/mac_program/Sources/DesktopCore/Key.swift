/// A key by the number that macOS has for it on every keyboard (the `kVK_` constants of the Carbon headers).
public struct Key: Hashable, Sendable {
    public let code: UInt16

    public static let command = Key(code: 55)
    public static let shift = Key(code: 56)
    public static let option = Key(code: 58)
    public static let control = Key(code: 59)
    public static let modifiers = [command, shift, option, control]

    init(code: UInt16) {
        self.code = code
    }

    /// The keys that a model can name. Unlike on Ubuntu, `cmd` isn't `ctrl`.
    public init?(name: String) {
        let name = name.trimmingBlanks().lowercased()
        guard let code = Key.named[name] ?? (name.unicodeScalars.count == 1 ? Key.characters[name.unicodeScalars.first!] : nil) else { return nil }
        self.code = code
    }

    /// The two characters that are keys of their own.
    public init?(control: Unicode.Scalar) {
        switch control {
        case "\n": self.code = 36
        case "\t": self.code = 48
        default: return nil
        }
    }

    /// The key for a character on a US keyboard, and whether shift has to be held.
    public static func typing(_ character: Unicode.Scalar) -> (key: Key, shifted: Bool)? {
        if let key = Key(control: character) { return (key, false) }
        if let code = characters[character] { return (Key(code: code), false) }
        if let plain = shifted[character], let code = characters[plain] { return (Key(code: code), true) }
        return nil
    }

    /// Whether a real keyboard says of this key that it's one of the arrows, or one of the others beside the letters.
    public var isArrow: Bool { (123...126).contains(code) }
    public var isBeside: Bool { isArrow || [115, 116, 117, 119, 121].contains(code) || Key.functions.contains(code) }

    private static let functions: [UInt16] = [122, 120, 99, 118, 96, 97, 98, 100, 101, 109, 103, 111]

    private static let named: [String: UInt16] = [
        "enter": 36, "return": 36, "tab": 48, "space": 49, "backspace": 51, "delete": 117, "escape": 53, "esc": 53,
        "home": 115, "end": 119, "pageup": 116, "pagedown": 121, "left": 123, "right": 124, "down": 125, "up": 126,
        "cmd": 55, "command": 55, "shift": 56, "alt": 58, "option": 58, "ctrl": 59, "control": 59,
    ].merging(functions.enumerated().map { ("f\($0 + 1)", $1) }) { first, _ in first }

    private static let characters: [Unicode.Scalar: UInt16] = [
        "a": 0, "s": 1, "d": 2, "f": 3, "h": 4, "g": 5, "z": 6, "x": 7, "c": 8, "v": 9, "b": 11, "q": 12, "w": 13, "e": 14, "r": 15, "y": 16, "t": 17,
        "1": 18, "2": 19, "3": 20, "4": 21, "6": 22, "5": 23, "=": 24, "9": 25, "7": 26, "-": 27, "8": 28, "0": 29, "]": 30, "o": 31, "u": 32, "[": 33,
        "i": 34, "p": 35, "l": 37, "j": 38, "'": 39, "k": 40, ";": 41, "\\": 42, ",": 43, "/": 44, "n": 45, "m": 46, ".": 47, "`": 50, " ": 49,
    ]

    private static let shifted: [Unicode.Scalar: Unicode.Scalar] = {
        let pairs = zip("~!@#$%^&*()_+{}|:\"<>?ABCDEFGHIJKLMNOPQRSTUVWXYZ".unicodeScalars, "`1234567890-=[]\\;',./abcdefghijklmnopqrstuvwxyz".unicodeScalars)
        return Dictionary(uniqueKeysWithValues: pairs)
    }()
}

extension String {
    func trimmingBlanks() -> String {
        var some = Substring(self)
        while let first = some.first, first.isWhitespace { some.removeFirst() }
        while let last = some.last, last.isWhitespace { some.removeLast() }
        return String(some)
    }
}
