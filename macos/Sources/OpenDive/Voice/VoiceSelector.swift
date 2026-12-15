import AVFoundation
import NaturalLanguage
import OpenDiveCore

/// Chooses which installed voice speaks a sentence: the reply's language, the user's accent, the
/// best quality installed. Not thread-safe; owned by `Voice`'s synthesis queue.
final class VoiceSelector {
    /// Sentences shorter than this (in letters) keep the reply's language, since "OK." in a
    /// Chinese reply should not switch to an English voice.
    static let shortSentence = 12

    private let preferredLanguages: [String]
    private var candidates: [VoiceCandidate] = []
    private var cache: [String: AVSpeechSynthesisVoice?] = [:]

    init(preferredLanguages: [String] = Locale.preferredLanguages) {
        self.preferredLanguages = preferredLanguages
        reloadVoices()
    }

    /// Call when the installed voices change (the user downloaded a premium voice).
    func reloadVoices() {
        candidates = AVSpeechSynthesisVoice.speechVoices().map { voice in
            let quality: VoiceCandidate.Quality = switch voice.quality {
            case .premium: .premium
            case .enhanced: .enhanced
            default: .standard
            }
            return VoiceCandidate(
                identifier: voice.identifier,
                language: voice.language,
                quality: quality,
                isNovelty: voice.voiceTraits.contains(.isNoveltyVoice),
                isPersonal: voice.voiceTraits.contains(.isPersonalVoice))
        }
        cache.removeAll()
    }

    /// The locales OpenDive is most likely to speak, to warm up before the first reply.
    var likelyLocales: [String] {
        var result: [String] = []
        for tag in preferredLanguages.prefix(2) + ["en"] {
            let locale = SpeechLocales.resolve(tag, preferredLanguages: preferredLanguages)
            if !result.contains(locale) { result.append(locale) }
        }
        return result
    }

    /// The locale to speak `sentence` in, given the locale of the reply so far.
    func locale(for sentence: String, replyLocale: String?) -> String {
        let letters = sentence.filter(\.isLetter).count
        if let replyLocale, letters < Self.shortSentence, SpeechLocales.scriptLanguage(of: sentence) == nil {
            return replyLocale
        }
        return SpeechLocales.resolve(language(of: sentence), preferredLanguages: preferredLanguages)
    }

    func voice(for locale: String) -> AVSpeechSynthesisVoice? {
        if let cached = cache[locale] { return cached }
        let voice = VoiceRanking.best(for: locale, among: candidates)
            .flatMap { AVSpeechSynthesisVoice(identifier: $0.identifier) }
            ?? AVSpeechSynthesisVoice(language: locale)
        cache[locale] = voice
        return voice
    }

    /// A language tag for the sentence: "zh-Hans", "zh-Hant", "ja", "en", …
    private func language(of sentence: String) -> String {
        let recognizer = NLLanguageRecognizer()
        if let script = SpeechLocales.scriptLanguage(of: sentence) {
            guard script == "zh" else { return script }
            recognizer.languageConstraints = [.simplifiedChinese, .traditionalChinese]
            recognizer.processString(sentence)
            return recognizer.dominantLanguage == .traditionalChinese ? "zh-Hant" : "zh-Hans"
        }
        // Latin text: one of the user's own languages, or English.
        let latin = Set(preferredLanguages.map(SpeechLocales.base(of:)) + ["en"])
            .subtracting(["zh", "ja", "ko"])
        guard latin.count > 1 else { return latin.first ?? "en" }
        recognizer.languageConstraints = latin.map { NLLanguage(rawValue: $0) }
        recognizer.processString(sentence)
        return recognizer.dominantLanguage?.rawValue ?? "en"
    }
}
