import Foundation

/// A speech synthesis voice installed on the Mac, as far as choosing one is concerned.
public struct VoiceCandidate: Equatable, Sendable {
    public enum Quality: Int, Comparable, Sendable {
        case standard = 0, enhanced, premium
        public static func < (a: Quality, b: Quality) -> Bool { a.rawValue < b.rawValue }
    }

    public var identifier: String
    /// BCP 47, e.g. "en-US", "zh-CN".
    public var language: String
    public var quality: Quality
    /// Novelty voices (Bells, Bubbles, …) are jokes, not a person.
    public var isNovelty: Bool
    /// The user's own cloned voice; never speak as the user.
    public var isPersonal: Bool

    public init(identifier: String, language: String, quality: Quality, isNovelty: Bool = false, isPersonal: Bool = false) {
        self.identifier = identifier
        self.language = language
        self.quality = quality
        self.isNovelty = isNovelty
        self.isPersonal = isPersonal
    }
}

/// Picks the voice that sounds most like a person for a locale.
public enum VoiceRanking {
    /// The highest quality voice in the locale's language; ties go to the locale's region.
    /// Chinese voices only cross regions when nothing else is installed, because zh-HK speaks
    /// Cantonese and zh-TW a different accent and vocabulary.
    public static func best(for locale: String, among voices: [VoiceCandidate]) -> VoiceCandidate? {
        let base = SpeechLocales.base(of: locale)
        let region = SpeechLocales.region(of: locale)
        var usable = voices.filter { !$0.isNovelty && !$0.isPersonal && SpeechLocales.base(of: $0.language) == base }
        if base == "zh" {
            let local = usable.filter { SpeechLocales.region(of: $0.language) == region }
            if !local.isEmpty { usable = local }
        }
        return usable.min { a, b in
            if a.quality != b.quality { return a.quality > b.quality }
            let aLocal = SpeechLocales.region(of: a.language) == region
            let bLocal = SpeechLocales.region(of: b.language) == region
            if aLocal != bLocal { return aLocal }
            return a.identifier < b.identifier
        }
    }
}

/// Language tags for speaking and listening.
public enum SpeechLocales {
    /// Regions assumed for a language when the user's settings don't say.
    static let defaultRegions = ["en": "US", "ja": "JP", "ko": "KR", "zh": "CN"]
    /// Recognition always offers these, since OpenDive is built for both.
    static let fallbackRecognition = ["zh-CN", "en-US"]

    /// "zh-Hans-CN" → "zh".
    public static func base(of tag: String) -> String {
        subtags(tag).first?.lowercased() ?? ""
    }

    /// "zh-Hans-CN" → "CN"; nil when the tag has no region.
    public static func region(of tag: String) -> String? {
        subtags(tag).dropFirst().first { $0.count == 2 || ($0.count == 3 && $0.allSatisfy(\.isNumber)) }?.uppercased()
    }

    static func script(of tag: String) -> String? {
        subtags(tag).dropFirst().first { $0.count == 4 }?.capitalized
    }

    /// A language or locale made concrete for a voice or recognizer, e.g. "en" → "en-GB" for a
    /// British user, "zh-Hant" → "zh-TW". Unknown regions stay off ("de").
    public static func resolve(_ tag: String, preferredLanguages: [String]) -> String {
        let base = base(of: tag)
        if let region = region(of: tag) { return "\(base)-\(region)" }
        let script = script(of: tag)
        // The user's own variant of this language, if they have one.
        let own = preferredLanguages.first { pref in
            guard Self.base(of: pref) == base, region(of: pref) != nil else { return false }
            guard base == "zh", let script else { return true }
            return Self.chineseScript(of: pref) == script
        }
        if let own, let region = region(of: own) { return "\(base)-\(region)" }
        if base == "zh", script == "Hant" { return "zh-TW" }
        if let region = defaultRegions[base] { return "\(base)-\(region)" }
        return base
    }

    /// Locales to try for on-device recognition, most preferred first.
    public static func recognitionCandidates(preferredLanguages: [String]) -> [String] {
        var result: [String] = []
        for tag in preferredLanguages.map({ resolve($0, preferredLanguages: preferredLanguages) }) + fallbackRecognition
        where !result.contains(tag) {
            result.append(tag)
        }
        return result
    }

    /// The language a sentence must be spoken in because of its script, or nil for Latin text.
    public static func scriptLanguage(of text: String) -> String? {
        var han = false
        for scalar in text.unicodeScalars {
            switch scalar.value {
            case 0x3040...0x30FF: return "ja"                       // kana
            case 0xAC00...0xD7AF, 0x1100...0x11FF: return "ko"      // hangul
            case 0x3400...0x4DBF, 0x4E00...0x9FFF, 0xF900...0xFAFF: han = true
            default: break
            }
        }
        return han ? "zh" : nil
    }

    private static func chineseScript(of tag: String) -> String {
        if let script = script(of: tag) { return script }
        return ["TW", "HK", "MO"].contains(region(of: tag) ?? "") ? "Hant" : "Hans"
    }

    private static func subtags(_ tag: String) -> [String] {
        tag.split(whereSeparator: { $0 == "-" || $0 == "_" }).map(String.init)
    }
}
