import Testing
@testable import OpenDiveCore

@Suite("Live speech queue")
struct LiveSpeechQueueTests {
    @Test func speaksImmediatelyWhenTheUserIsQuiet() {
        var queue = LiveSpeechQueue()
        #expect(queue.receive("Hello there.") == ["Hello there."])
        #expect(queue.receive("  ") == [])
        #expect(queue.pendingCount == 0)
    }

    @Test func holdsRepliesUntilTheUserStopsTalking() {
        var queue = LiveSpeechQueue()
        queue.userSpeechStarted()
        #expect(queue.receive("Hi there!") == [])
        #expect(queue.receive("Two plus two is four.") == [])
        #expect(queue.pendingCount == 2)
        #expect(queue.userSpeechEnded() == ["Hi there!", "Two plus two is four."])
        #expect(queue.pendingCount == 0)
        #expect(queue.isUserSpeaking == false)
    }

    @Test func bargeInDropsQueuedReplies() {
        var queue = LiveSpeechQueue()
        queue.userSpeechStarted()
        _ = queue.receive("Stale answer")
        #expect(queue.userSpeechStarted() == true)
        #expect(queue.pendingCount == 0)
        #expect(queue.userSpeechEnded() == [])
    }

    @Test func interruptionAndResetClearState() {
        var queue = LiveSpeechQueue()
        queue.userSpeechStarted()
        _ = queue.receive("Old")
        queue.interrupted()
        #expect(queue.isUserSpeaking == false)
        #expect(queue.pendingCount == 0)
        #expect(queue.receive("New") == ["New"])

        queue.userSpeechStarted()
        _ = queue.receive("Held")
        queue.reset()
        #expect(queue.userSpeechEnded() == [])
    }
}
