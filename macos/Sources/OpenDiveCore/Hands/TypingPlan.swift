import Foundation

/// One step of typing: a short run of text posted as a single Unicode key event, or a key press
/// for characters that apps expect as real keys (return, tab).
public enum TypingChunk: Equatable, Sendable {
    case text(String)
    /// A canonical key name, `return` or `tab`.
    case key(String)
}

/// Splits text for `CGEventKeyboardSetUnicodeString`, which takes only a few UTF-16 units per
/// event. Characters are never split, so emoji and accented letters arrive whole.
public enum TypingPlan {
    public static let defaultMaxUnits = 16

    public static func chunks(_ text: String, maxUnits: Int = defaultMaxUnits) -> [TypingChunk] {
        var chunks: [TypingChunk] = []
        var run = ""

        func flush() {
            if !run.isEmpty { chunks.append(.text(run)) }
            run = ""
        }

        for character in text {
            switch character {
            case "\n", "\r", "\r\n":
                flush()
                chunks.append(.key("return"))
            case "\t":
                flush()
                chunks.append(.key("tab"))
            default:
                let units = character.utf16.count
                if units > maxUnits {
                    flush()
                    chunks.append(contentsOf: splitOversized(character, maxUnits: maxUnits).map(TypingChunk.text))
                    continue
                }
                if run.utf16.count + units > maxUnits { flush() }
                run.append(character)
            }
        }
        flush()
        return chunks
    }

    /// A single character longer than one event allows (a long run of combining marks) is split
    /// between Unicode scalars, the best that can be done.
    private static func splitOversized(_ character: Character, maxUnits: Int) -> [String] {
        var parts: [String] = []
        var part = String.UnicodeScalarView()
        var units = 0
        for scalar in character.unicodeScalars {
            let size = scalar.utf16.count
            if units + size > maxUnits, !part.isEmpty {
                parts.append(String(part))
                part = String.UnicodeScalarView()
                units = 0
            }
            part.append(scalar)
            units += size
        }
        if !part.isEmpty { parts.append(String(part)) }
        return parts
    }
}
