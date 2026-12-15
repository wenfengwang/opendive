import Foundation
import Testing
@testable import OpenDiveCore

@Suite("Gateway settings")
struct GatewayPreferencesTests {
    private let domain = "ai.opendive.tests.\(UUID().uuidString)"
    private var defaults: UserDefaults { UserDefaults(suiteName: domain)! }

    @Test func freshSettingsUseTheLocalAudioGateway() throws {
        let preferences = GatewayPreferences(defaults: defaults)
        let configuration = try preferences.configuration { _ in nil }
        #expect(configuration == GatewayConfiguration())
        #expect(preferences.models == [GatewayConfiguration.defaultModel])
    }

    @Test func normalizesAddressesBeforeSelectingTheKey() throws {
        var preferences = GatewayPreferences(defaults: defaults)
        for (input, account) in [
            (" http://LOCALHOST:3425/v1/ ", "http://localhost:3425/v1"),
            ("http://127.0.0.1:4000", "http://127.0.0.1:4000/v1"),
            ("https://[::1]:443/", "https://[::1]:443/v1"),
        ] {
            preferences.address = input
            let configuration = try preferences.configuration {
                #expect($0 == account)
                return "test-value"
            }
            #expect(configuration.baseURL.absoluteString == account)
            #expect(configuration.apiKey == "test-value")
        }
    }

    @Test func rejectsInvalidAddressesBeforeAccessingSecrets() {
        var preferences = GatewayPreferences(defaults: defaults)
        for input in [
            "ftp://localhost/v1", "http://example.org/v1", "http://localhost.example.org/v1",
            "http://192.168.1.4/v1", "http://[::]/v1", "http://127.0.0.1:65536", "http://localhost:0",
            "http://localhost:/v1", "http://localhost:9999999999999999999999999/",
            "http://user:private@localhost/v1", "http://localhost/v1?key=private",
            "http://127.0.0.1/v1#private", "http://localhost/v1/responses", "http://%6cocalhost/v1", "",
        ] {
            preferences.address = input
            do {
                _ = try preferences.configuration { _ in
                    Issue.record("Looked up a key for an invalid address")
                    return nil
                }
                Issue.record("Accepted an invalid address")
            } catch {
                #expect(!error.localizedDescription.contains("private"))
            }
        }
    }

    @Test func onlySelectsOpenAIModelsWithTextAudioAndVision() throws {
        let defaults = defaults
        defer { defaults.removePersistentDomain(forName: domain) }
        var preferences = GatewayPreferences(defaults: defaults)
        let multimodal = ["text", "image", "audio"]
        let eligible = GatewayModel(id: "codex/voice", inputModalities: multimodal)
        try preferences.updateModels([
            GatewayModel(id: "codex/text", inputModalities: ["text", "image"]),
            GatewayModel(id: "codex/speech", inputModalities: ["text", "audio"]),
            GatewayModel(id: "other/voice", inputModalities: multimodal),
            eligible, eligible,
        ])
        #expect(preferences.models == [eligible.id])
        #expect(preferences.model == eligible.id)
        preferences.model = "codex/text"
        #expect(throws: GatewayError.self) { try preferences.configuration { _ in nil } }
        preferences.model = eligible.id
        try preferences.save(defaults: defaults, key: nil) { _, _ in Issue.record("Unexpected key write") }
        var reloaded = GatewayPreferences(defaults: defaults)
        #expect(try reloaded.configuration { _ in nil }.model == eligible.id)
        reloaded.address = "http://localhost:5000/v1"
        #expect(reloaded.model == GatewayConfiguration.defaultModel)
        #expect(reloaded.models == [GatewayConfiguration.defaultModel])
        #expect(throws: GatewayError.self) { try reloaded.updateModels([]) }
    }

    @Test func keyChangesAreExplicitAndScopedToTheAddress() throws {
        let defaults = defaults
        defer { defaults.removePersistentDomain(forName: domain) }
        var keys: [String: String] = [:]
        var preferences = GatewayPreferences(defaults: defaults)
        try preferences.save(defaults: defaults, key: " test-value ") { keys[$0] = $1 }
        #expect(!String(describing: defaults.persistentDomain(forName: domain)).contains("test-value"))
        try preferences.save(defaults: defaults, key: nil) { _, _ in Issue.record("Unexpected key write") }
        #expect(try preferences.configuration { keys[$0] }.apiKey == "test-value")
        preferences.address = "http://127.0.0.1:5000/"
        #expect(try preferences.configuration { keys[$0] }.apiKey == nil)
        try preferences.save(defaults: defaults, key: "second") { keys[$0] = $1 }
        let reloaded = GatewayPreferences(defaults: defaults)
        #expect(try reloaded.configuration { keys[$0] }.apiKey == "second")
        try reloaded.save(defaults: defaults, key: "") { keys[$0] = $1 }
        #expect(try reloaded.configuration { keys[$0] }.apiKey == nil)
        #expect(keys == [GatewayConfiguration.defaultBaseURL.absoluteString: "test-value"])
    }

    @Test func invalidKeysAndKeychainFailuresLeaveSavedSettingsUnchanged() throws {
        let defaults = defaults
        defer { defaults.removePersistentDomain(forName: domain) }
        var preferences = GatewayPreferences(defaults: defaults)
        preferences.address = "http://localhost:5000/v1"
        for key in ["private\r\nheader", "private value", "  "] {
            #expect(throws: GatewayError.self) {
                try preferences.save(defaults: defaults, key: key) { _, _ in Issue.record("Unexpected key write") }
            }
        }
        enum Failure: Error { case locked }
        #expect(throws: Failure.locked) {
            try preferences.save(defaults: defaults, key: "test-value") { _, _ in throw Failure.locked }
        }
        #expect(GatewayPreferences(defaults: defaults).address == GatewayConfiguration.defaultBaseURL.absoluteString)
    }
}
