import Testing
@testable import OpenDiveCore

@Suite("Hands: app names")
struct HandsAppMatchTests {
    let apps = [
        AppCandidate(names: ["Safari"], path: "/Applications/Safari.app"),
        AppCandidate(names: ["Notes", "备忘录"], path: "/System/Applications/Notes.app"),
        AppCandidate(names: ["Notes Pro"], path: "/Applications/Notes Pro.app"),
        AppCandidate(names: ["Google Chrome"], path: "/Applications/Google Chrome.app"),
        AppCandidate(names: ["System Settings", "系统设置"], path: "/System/Applications/System Settings.app"),
        AppCandidate(names: ["Visual Studio Code", "Code"], path: "/Applications/Visual Studio Code.app"),
        AppCandidate(names: ["Microsoft Word"], path: "/Applications/Microsoft Word.app"),
        AppCandidate(names: ["Microsoft Excel"], path: "/Applications/Microsoft Excel.app"),
        AppCandidate(names: ["Café Manager"], path: "/Applications/Café Manager.app"),
    ]

    func match(_ query: String) -> String? {
        AppNameMatcher.bestMatch(for: query, in: apps)?.path
    }

    @Test func exactNamesMatchIgnoringCaseSpacingAndSuffix() {
        #expect(match("safari") == "/Applications/Safari.app")
        #expect(match("  SAFARI.app ") == "/Applications/Safari.app")
        #expect(match("systemsettings") == "/System/Applications/System Settings.app")
    }

    @Test func exactBeatsPrefix() {
        #expect(match("notes") == "/System/Applications/Notes.app")
        #expect(match("notes pro") == "/Applications/Notes Pro.app")
    }

    @Test func localizedNamesMatch() {
        #expect(match("备忘录") == "/System/Applications/Notes.app")
        #expect(match("系统设置") == "/System/Applications/System Settings.app")
    }

    @Test func partialNamesMatchAUniqueApp() {
        #expect(match("chrome") == "/Applications/Google Chrome.app")
        #expect(match("word") == "/Applications/Microsoft Word.app")
    }

    @Test func ambiguousPartialNamesDoNotGuess() {
        #expect(match("microsoft") == nil)
    }

    @Test func diacriticsAreIgnored() {
        #expect(match("cafe manager") == "/Applications/Café Manager.app")
    }

    @Test func commonAliases() {
        #expect(match("System Preferences") == "/System/Applications/System Settings.app")
        #expect(match("vscode") == "/Applications/Visual Studio Code.app")
    }

    @Test func unknownAppsAndTinyQueriesDoNotMatch() {
        #expect(match("Photoshop") == nil)
        #expect(match("o") == nil)
        #expect(match("") == nil)
    }

    @Test func earlierCandidatesWinTies() {
        let twice = [
            AppCandidate(names: ["Safari"], path: "/Applications/Safari.app"),
            AppCandidate(names: ["Safari"], path: "/Users/me/Applications/Safari.app"),
        ]
        #expect(AppNameMatcher.bestMatch(for: "safari", in: twice)?.path == "/Applications/Safari.app")
    }
}
