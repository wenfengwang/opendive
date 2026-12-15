import Testing
@testable import OpenDiveCore

@Suite("Local transcript finality")
struct VoiceUtteranceTranscriptTests {
    @Test func identicalFinalResultUpgradesAPartial() {
        var transcript = UtteranceTranscript()
        #expect(!transcript.isFinal(at: 2))
        transcript.update("yes", isFinal: false, failed: false, through: 2.1)
        #expect(transcript.text == "yes")
        #expect(!transcript.isFinal(at: 2))
        transcript.update("yes", isFinal: true, failed: false, through: 2.2)
        #expect(transcript.isFinal(at: 2))
        #expect(!transcript.isFinal(at: 2.3))
    }

    @Test func incompleteRecognitionCannotFinalizeAnEarlierCaption() {
        var transcript = UtteranceTranscript()
        transcript.update("yes", isFinal: false, failed: false, through: 1)
        for text in [nil, "", "   "] as [String?] {
            transcript.update(text, isFinal: true, failed: false, through: 2)
            #expect(transcript.text == "yes")
            #expect(!transcript.isFinal(at: 1))
        }
        transcript.update("yes", isFinal: true, failed: true, through: 2)
        #expect(!transcript.isFinal(at: 1))
        transcript.update("yes", isFinal: true, failed: false, through: nil)
        #expect(!transcript.isFinal(at: 1))
    }

    @Test func correctionReplacesTextAndInvalidatesPriorFinality() {
        var transcript = UtteranceTranscript()
        transcript.update("yes", isFinal: true, failed: false, through: 1)
        transcript.update("yes, but wait", isFinal: false, failed: false, through: 2)
        #expect(transcript.text == "yes, but wait")
        #expect(!transcript.isFinal(at: 1))
    }
}
