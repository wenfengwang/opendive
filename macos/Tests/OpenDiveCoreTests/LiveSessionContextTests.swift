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

    @Test func describesTheSessionBar() {
        let text = LiveSessionContext.instructions()
        #expect(text.contains("session bar"))
        #expect(text.contains("Never click"))
    }

    @Test func explainsResultsAboutOpenDivesOwnWindows() {
        let text = LiveSessionContext.instructions()
        #expect(text.contains("opendive_frontmost"))
        #expect(text.contains("opendive_window"))
    }

    @Test func allowsDrawingAndSaysWhereDrawingsAppear() {
        let text = LiveSessionContext.instructions()
        #expect(!text.contains("Do not use drawing commands"))
        #expect(text.contains("appear on screen and in your video"))
    }
}
