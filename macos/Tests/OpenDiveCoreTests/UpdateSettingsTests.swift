import Foundation
import Testing
@testable import OpenDiveCore

@Suite("Updates: when the updater may run")
struct UpdateSettingsTests {
    let validKey = Data(repeating: 7, count: 32).base64EncodedString()

    @Test func runsWithAnEdDSAPublicKey() {
        #expect(UpdateSettings(info: ["SUPublicEDKey": validKey]).canCheckForUpdates)
    }

    @Test func staysOffWithoutAKey() {
        #expect(!UpdateSettings(info: [:]).canCheckForUpdates)
        #expect(!UpdateSettings(info: ["SUPublicEDKey": ""]).canCheckForUpdates)
    }

    @Test func staysOffWithThePlaceholderOrAMalformedKey() {
        #expect(!UpdateSettings(info: ["SUPublicEDKey": "REPLACE_WITH_SPARKLE_PUBLIC_ED_KEY"]).canCheckForUpdates)
        #expect(!UpdateSettings(info: ["SUPublicEDKey": "not base64"]).canCheckForUpdates)
        #expect(!UpdateSettings(info: ["SUPublicEDKey": Data(count: 16).base64EncodedString()]).canCheckForUpdates)
        #expect(!UpdateSettings(info: ["SUPublicEDKey": 42]).canCheckForUpdates)
    }
}
