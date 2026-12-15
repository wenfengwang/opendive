import Foundation
import Testing
@testable import OpenDiveCore

@Suite("Live session context")
struct LiveSessionContextTests {
    @Test func asksForSpokenRepliesInLabels() {
        let text = LiveSessionContext.instructions()
        #expect(text.contains("computer.label"))
    }

    @Test func fitsTheSessionRequest() {
        let text = LiveSessionContext.instructions()
        #expect(!text.isEmpty)
        #expect(text.utf8.count <= LiveSessionRequest.maximumContextBytes)
    }
}
