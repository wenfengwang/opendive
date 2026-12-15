import Foundation
import Testing
@testable import OpenDiveCore

@Suite("Session bar transcript")
struct BarTranscriptTests {
    @Test func partialRecognitionReplacesOnlyTheDraft() {
        var line = BarTranscript()
        line.update("Monday?", at: 10)
        line.update("Thur", isFinal: false, at: 11)
        line.update("Thursday", isFinal: false, at: 11.2)
        #expect(line.text == "Monday?   Thursday")
        line.update("Thursday at three.", at: 12)
        #expect(line.text == "Monday?   Thursday at three.")
        line.update("Done.", at: 13)
        #expect(line.text == "Monday?   Thursday at three.   Done.")
    }

    @Test func anEmptyFinalKeepingTheLastPartialNeverDuplicatesIt() {
        var line = BarTranscript()
        line.update("See you", isFinal: false, at: 1)
        line.update("", at: 2)
        line.update("Bye", isFinal: false, at: 3)
        #expect(line.text == "See you   Bye")
    }

    @Test func scrollingIsLinearAndExpiresAfterSixSeconds() {
        var line = BarTranscript()
        #expect(line.text.isEmpty)
        line.update("hello", at: 10)
        #expect(line.progress(at: 10) == 0)
        #expect(line.progress(at: 13) == 0.5)
        #expect(line.progress(at: 16) == 1)
        line.update("again", at: 20)
        #expect(line.text == "again")
    }

    @Test func repeatedPartialOrFinalDoesNotRestartTheScroll() {
        var line = BarTranscript()
        line.update("ready", isFinal: false, at: 10)
        line.update("ready", isFinal: false, at: 11)
        line.update("ready", at: 12)
        #expect(line.progress(at: 13) == 0.5)
    }

    @Test func liveWordsStayVisibleThroughTheFinalRecognitionUpdate() {
        var line = BarTranscript()
        line.update("Long utterance", isFinal: false, at: 1)
        #expect(line.offset(width: 220, latestWidth: 220, viewport: 132, at: 1) == -98)
        line.update("Long utterance.", at: 2)
        #expect(line.offset(width: 225, latestWidth: 225, viewport: 132, at: 2) == -103)
        #expect(line.offset(width: 225, latestWidth: 225, viewport: 132, at: 8) == -225)
    }

    @Test func aWholeSpokenReplyStartsAtTheFirstWord() {
        var line = BarTranscript()
        line.update("Long utterance", isFinal: false, at: 1)
        line.update("Long utterance.", at: 2)
        line.update("A complete sentence in reply.", at: 3)
        #expect(line.offset(width: 500, latestWidth: 270, viewport: 132, at: 3) == -220)
        #expect(line.offset(width: 500, latestWidth: 270, viewport: 132, at: 6) == -360)
    }

    @Test func keepsOneBoundedLineForLongConversations() {
        var line = BarTranscript()
        for n in 0..<500 { line.update("word\n\(n)", at: Double(n)) }
        #expect(line.text.hasSuffix("word 499"))
        #expect(!line.text.contains("\n"))
        #expect(line.text.count <= 256)
    }
}
