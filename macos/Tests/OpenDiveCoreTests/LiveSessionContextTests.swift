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

    @Test func explainsTheMultiDisplayCompositeAndPeeking() {
        let text = LiveSessionContext.instructions()
        #expect(text.contains("numbered thumbnails"))
        #expect(text.contains("Clicking a thumbnail shows that display in the large view"))
        #expect(text.contains("stale_context"))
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
        #expect(text.contains("(label, rect, fill, line, circle, arc, polyline, ink, platter)"))
    }

    @Test func proactiveModeReadsRepliesAloudAndReportsProgress() {
        let text = LiveSessionContext.instructions(speakingMode: .proactive)
        #expect(text.contains("OpenDive reads label text aloud"))
        #expect(text.contains("When you start a task"))
        #expect(!text.contains("not read aloud"))
    }

    @Test func silentModeWorksQuietlyAndOnlyLabelsWhenNeeded() {
        let text = LiveSessionContext.instructions(speakingMode: .silent)
        #expect(text.contains("not read aloud"))
        #expect(text.contains("Work quietly"))
        #expect(!text.contains("OpenDive reads label text aloud"))
        #expect(!text.contains("When you start a task"))
    }

    @Test func letsTheModelEndTheSession() {
        let text = LiveSessionContext.instructions()
        #expect(text.contains("end the session"))
        #expect(text.contains("computer.hangup"))
    }

    @Test func bothModesShareTheRestOfTheInstructions() {
        for mode in LiveSpeakingMode.allCases {
            let text = LiveSessionContext.instructions(speakingMode: mode)
            #expect(text.contains("computer.label"), "\(mode)")
            #expect(text.contains("session bar"), "\(mode)")
            #expect(text.contains("appear on screen and in your video"), "\(mode)")
            #expect(text.contains("computer.hangup"), "\(mode)")
            #expect(text.utf8.count <= LiveSessionRequest.maximumContextBytes, "\(mode)")
        }
    }
}
