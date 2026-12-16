import Foundation
import Testing
@testable import OpenDiveCore

@Suite("Live session preferences")
struct LiveSessionPreferencesTests {
    private func makeDirectory() -> URL {
        FileManager.default.temporaryDirectory.appendingPathComponent("opendive-prefs-\(UUID().uuidString)")
    }

    @Test func defaultsToProactiveSpeakingAndAutomaticApproval() {
        let preferences = LiveSessionPreferences()
        #expect(preferences.speakingMode == .proactive)
        #expect(preferences.confirmationMode == .autoApprove)
    }

    @Test func decodesMissingOrUnknownModesAsProactive() throws {
        let decoder = JSONDecoder()
        #expect(try decoder.decode(LiveSessionPreferences.self, from: Data("{}".utf8)).speakingMode == .proactive)
        #expect(try decoder.decode(LiveSessionPreferences.self, from: Data(#"{"speakingMode":"chatty"}"#.utf8)).speakingMode == .proactive)
        #expect(try decoder.decode(LiveSessionPreferences.self, from: Data(#"{"speakingMode":"silent"}"#.utf8)).speakingMode == .silent)
    }

    @Test func recordsSessionsUnlessTurnedOff() throws {
        let decoder = JSONDecoder()
        #expect(LiveSessionPreferences().recordsSessions)
        #expect(try decoder.decode(LiveSessionPreferences.self, from: Data("{}".utf8)).recordsSessions)
        #expect(try decoder.decode(LiveSessionPreferences.self, from: Data(#"{"recordsSessions":false}"#.utf8)).recordsSessions == false)
    }

    @Test func savesPrivatelyAndLoadsBack() throws {
        let directory = makeDirectory()
        defer { try? FileManager.default.removeItem(at: directory) }
        let url = directory.appendingPathComponent("live.json")
        var preferences = LiveSessionPreferences()
        preferences.speakingMode = .silent
        preferences.recordsSessions = false
        #expect(LiveSessionPreferences.save(preferences, to: url))
        #expect(LiveSessionPreferences.load(from: url) == preferences)
        let file = try FileManager.default.attributesOfItem(atPath: url.path)
        let folder = try FileManager.default.attributesOfItem(atPath: directory.path)
        #expect((file[.posixPermissions] as? NSNumber)?.intValue == 0o600)
        #expect((folder[.posixPermissions] as? NSNumber)?.intValue == 0o700)
    }

    @Test func fallsBackToDefaultsWhenTheFileIsMissingOrUnreadable() throws {
        let directory = makeDirectory()
        defer { try? FileManager.default.removeItem(at: directory) }
        let url = directory.appendingPathComponent("live.json")
        #expect(LiveSessionPreferences.load(from: url) == LiveSessionPreferences())
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        try Data("not json".utf8).write(to: url)
        #expect(LiveSessionPreferences.load(from: url) == LiveSessionPreferences())
    }
}
