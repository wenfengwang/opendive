import Testing
@testable import OpenDiveCore

@Suite("Voice choice")
struct VoiceChoiceTests {
    private func voice(_ id: String, _ language: String, _ quality: VoiceCandidate.Quality = .standard,
                       novelty: Bool = false, personal: Bool = false) -> VoiceCandidate {
        VoiceCandidate(identifier: id, language: language, quality: quality, isNovelty: novelty, isPersonal: personal)
    }

    // MARK: Locales

    @Test func resolvesALanguageToTheUsersRegion() {
        let prefs = ["zh-Hans-CN", "en-GB"]
        #expect(SpeechLocales.resolve("en", preferredLanguages: prefs) == "en-GB")
        #expect(SpeechLocales.resolve("zh-Hans", preferredLanguages: prefs) == "zh-CN")
        #expect(SpeechLocales.resolve("zh", preferredLanguages: prefs) == "zh-CN")
        #expect(SpeechLocales.resolve("zh-Hant", preferredLanguages: prefs) == "zh-TW")
        #expect(SpeechLocales.resolve("zh-Hant", preferredLanguages: ["zh-Hant-HK"]) == "zh-HK")
        #expect(SpeechLocales.resolve("en", preferredLanguages: ["fr-FR"]) == "en-US")
        #expect(SpeechLocales.resolve("fr", preferredLanguages: ["fr-CA"]) == "fr-CA")
        #expect(SpeechLocales.resolve("ja", preferredLanguages: []) == "ja-JP")
        #expect(SpeechLocales.resolve("de", preferredLanguages: []) == "de")
    }

    @Test func recognitionFollowsTheUsersLanguagesThenFallsBack() {
        #expect(SpeechLocales.recognitionCandidates(preferredLanguages: ["zh-Hans-CN", "en-US"]) == ["zh-CN", "en-US"])
        #expect(SpeechLocales.recognitionCandidates(preferredLanguages: ["en-GB"]) == ["en-GB", "zh-CN", "en-US"])
        #expect(SpeechLocales.recognitionCandidates(preferredLanguages: ["fr-FR", "en"]) == ["fr-FR", "en-US", "zh-CN"])
        #expect(SpeechLocales.recognitionCandidates(preferredLanguages: []) == ["zh-CN", "en-US"])
    }

    @Test func baseLanguage() {
        #expect(SpeechLocales.base(of: "zh-Hans-CN") == "zh")
        #expect(SpeechLocales.base(of: "en_US") == "en")
        #expect(SpeechLocales.base(of: "EN") == "en")
    }

    // MARK: Voices

    @Test func prefersTheBestQualityInTheLanguage() {
        let voices = [
            voice("compact", "en-US"),
            voice("premium-gb", "en-GB", .premium),
            voice("enhanced-us", "en-US", .enhanced),
            voice("zh", "zh-CN", .premium),
        ]
        #expect(VoiceRanking.best(for: "en-US", among: voices)?.identifier == "premium-gb")
    }

    @Test func breaksQualityTiesByRegion() {
        let voices = [voice("au", "en-AU", .enhanced), voice("us", "en-US", .enhanced), voice("gb", "en-GB", .enhanced)]
        #expect(VoiceRanking.best(for: "en-GB", among: voices)?.identifier == "gb")
        #expect(VoiceRanking.best(for: "en-US", among: voices)?.identifier == "us")
    }

    @Test func chineseNeverCrossesRegion() {
        // A Cantonese (zh-HK) or Taiwanese voice must not read Mandarin for a mainland user.
        let voices = [voice("hk", "zh-HK", .premium), voice("tw", "zh-TW", .enhanced), voice("cn", "zh-CN")]
        #expect(VoiceRanking.best(for: "zh-CN", among: voices)?.identifier == "cn")
        #expect(VoiceRanking.best(for: "zh-HK", among: voices)?.identifier == "hk")
        // With nothing in the region, any Chinese voice beats silence.
        #expect(VoiceRanking.best(for: "zh-CN", among: [voice("tw", "zh-TW")])?.identifier == "tw")
    }

    @Test func skipsNoveltyAndPersonalVoices() {
        let voices = [voice("bells", "en-US", .premium, novelty: true), voice("me", "en-US", .premium, personal: true),
                      voice("plain", "en-US")]
        #expect(VoiceRanking.best(for: "en-US", among: voices)?.identifier == "plain")
    }

    @Test func nothingInTheLanguage() {
        #expect(VoiceRanking.best(for: "ko-KR", among: [voice("us", "en-US")]) == nil)
    }

    @Test func isDeterministic() {
        let voices = [voice("b", "en-US", .enhanced), voice("a", "en-US", .enhanced)]
        #expect(VoiceRanking.best(for: "en-US", among: voices)?.identifier == "a")
        #expect(VoiceRanking.best(for: "en-US", among: voices.reversed())?.identifier == "a")
    }

    // MARK: Script

    @Test func detectsScriptsThatNeedTheirOwnVoice() {
        #expect(SpeechLocales.scriptLanguage(of: "好的，我来打开。") == "zh")
        #expect(SpeechLocales.scriptLanguage(of: "OK, 我来") == "zh")
        #expect(SpeechLocales.scriptLanguage(of: "わかりました") == "ja")
        #expect(SpeechLocales.scriptLanguage(of: "漢字とかな") == "ja")
        #expect(SpeechLocales.scriptLanguage(of: "알겠습니다") == "ko")
        #expect(SpeechLocales.scriptLanguage(of: "Sure, opening it.") == nil)
    }
}
