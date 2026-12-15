import Foundation

/// Cuts a reply that streams in as text deltas into sentences the Mac can speak one at a time,
/// so OpenDive starts talking before the whole reply has arrived.
///
/// A sentence ends at `. ! ?` followed by a space, at `。！？；…` (no space needed in Chinese), or at a
/// line break. Closing quotes and brackets stay with their sentence. A period inside a number
/// (3.5), after an abbreviation (e.g., Dr., U.S.) or after a list number (1.) does not end one.
/// Run-on text longer than `softLimit` characters is broken after a comma. Markdown emphasis,
/// code ticks, headings and bullets are removed, since they are not meant to be heard.
public struct SentenceSplitter: Sendable {
    static let strongTerminators: Set<Character> = ["。", "！", "？", "；", "…"]
    static let asciiTerminators: Set<Character> = [".", "!", "?"]
    static let closers: Set<Character> = ["\"", "'", "”", "’", ")", "]", "}", "）", "」", "』", "》", "*", "`"]
    static let softBreaks: Set<Character> = ["，", ",", "、", "：", ":"]
    static let abbreviations: Set<String> = [
        // Words that also end sentences ("no.", "etc.") are left out on purpose.
        "mr", "mrs", "ms", "dr", "prof", "sr", "jr", "st", "vs", "inc", "ltd", "approx", "fig", "dept",
        "mt", "ft", "jan", "feb", "apr", "jun", "jul", "aug", "sep", "sept", "oct", "nov", "dec",
    ]

    public let softLimit: Int
    private var pending: [Character] = []
    private var scanFrom = 0

    public init(softLimit: Int = 100) {
        self.softLimit = max(1, softLimit)
    }

    /// Adds a delta and returns the sentences it completed.
    public mutating func append(_ delta: String) -> [String] {
        pending.append(contentsOf: delta)
        return extract(atEnd: false)
    }

    /// The reply is complete: returns everything still pending.
    public mutating func finish() -> [String] {
        var sentences = extract(atEnd: true)
        if let rest = Self.speakable(pending) { sentences.append(rest) }
        reset()
        return sentences
    }

    /// Drops pending text (the reply was interrupted).
    public mutating func reset() {
        pending.removeAll()
        scanFrom = 0
    }

    // MARK: - Scanning

    private mutating func extract(atEnd: Bool) -> [String] {
        var sentences: [String] = []
        var i = scanFrom
        while i < pending.count {
            let c = pending[i]
            if c == "\n" {
                emit(through: i, into: &sentences)
                i = 0
                continue
            }
            guard Self.strongTerminators.contains(c) || Self.asciiTerminators.contains(c) else {
                i += 1
                continue
            }
            // The run of terminators and closing marks that follows, e.g. `?!”`.
            var j = i + 1
            var strong = Self.strongTerminators.contains(c)
            while j < pending.count, Self.isPartOfEnding(pending[j]) {
                if Self.strongTerminators.contains(pending[j]) { strong = true }
                j += 1
            }
            if j == pending.count && !atEnd {
                // What comes next decides: wait for it.
                scanFrom = i
                return sentences + softBreak()
            }
            let next: Character? = j < pending.count ? pending[j] : nil
            if strong || isBoundary(terminatorAt: i, runEnd: j, next: next) {
                emit(through: j - 1, into: &sentences)
                i = 0
            } else {
                i = j
            }
        }
        scanFrom = pending.count
        return sentences + softBreak()
    }

    /// Whether an ASCII terminator at `index`, whose run ends before `runEnd`, ends a sentence.
    private func isBoundary(terminatorAt index: Int, runEnd: Int, next: Character?) -> Bool {
        if let next {
            guard next.isWhitespace || Self.isCJK(next) else { return false }
        }
        // Only a lone period can belong to an abbreviation or a list number; "?", "!" and "..." end.
        guard pending[index] == ".", runEnd == index + 1 || !Self.asciiTerminators.contains(pending[index + 1])
        else { return true }
        return !isAbbreviationOrListNumber(periodAt: index)
    }

    private func isAbbreviationOrListNumber(periodAt index: Int) -> Bool {
        var start = index
        while start > 0, pending[start - 1].isLetter || pending[start - 1] == "." { start -= 1 }
        let word = String(pending[start..<index])
        if word.contains(".") { return true }                                 // e.g, U.S, p.m
        if word.count == 1, let letter = word.first, letter.isUppercase { return true }   // J. Smith
        if Self.abbreviations.contains(word.lowercased()) { return true }
        // "1." at the start of a line is a list number, not a sentence.
        let before = String(pending[0..<index]).trimmingCharacters(in: .whitespaces)
        return !before.isEmpty && before.count <= 3 && before.allSatisfy(\.isNumber)
    }

    /// Breaks run-on text after its last comma once it reaches `softLimit` characters.
    private mutating func softBreak() -> [String] {
        guard pending.count >= softLimit,
              let k = pending.dropLast().lastIndex(where: { Self.softBreaks.contains($0) })
        else { return [] }
        var sentences: [String] = []
        emit(through: k, into: &sentences)
        return sentences
    }

    private mutating func emit(through index: Int, into sentences: inout [String]) {
        if let sentence = Self.speakable(pending[...index]) { sentences.append(sentence) }
        pending.removeFirst(index + 1)
        scanFrom = 0
    }

    // MARK: - Characters

    private static func isPartOfEnding(_ c: Character) -> Bool {
        strongTerminators.contains(c) || asciiTerminators.contains(c) || closers.contains(c)
    }

    static func isCJK(_ c: Character) -> Bool {
        c.unicodeScalars.contains { scalar in
            switch scalar.value {
            case 0x3040...0x30FF, 0x3400...0x4DBF, 0x4E00...0x9FFF, 0xAC00...0xD7AF, 0xF900...0xFAFF: true
            default: false
            }
        }
    }

    /// The text cleaned for speech, or nil when nothing in it can be said.
    static func speakable<C: Collection>(_ characters: C) -> String? where C.Element == Character {
        var text = String(characters.filter { $0 != "*" && $0 != "`" })
            .trimmingCharacters(in: .whitespacesAndNewlines)
        while text.hasPrefix("#") { text.removeFirst() }
        for bullet in ["- ", "• ", "+ "] where text.hasPrefix(bullet) {
            text.removeFirst(bullet.count)
        }
        text = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard text.contains(where: { $0.isLetter || $0.isNumber }) else { return nil }
        return text
    }
}
