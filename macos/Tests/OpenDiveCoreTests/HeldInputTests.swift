import Foundation
import os
import Testing
@testable import OpenDiveCore

@Suite("Hands: releasing synthetic input")
struct HeldInputTests {
    @Test func stalledActionDoesNotDelayTakeover() throws {
        let events = OSAllocatedUnfairLock(initialState: [String]())
        let held = HeldInput<String>(interrupted: { false }) { event in events.withLock { $0.append(event) } }
        let action = DispatchQueue(label: "test.blocked-action")
        let takeover = DispatchQueue(label: "test.takeover", qos: .userInteractive)
        let stalled = DispatchSemaphore(value: 0)
        let finished = DispatchSemaphore(value: 0)
        let baseline = OSAllocatedUnfairLock(initialState: 0.0)
        let releaseTime = OSAllocatedUnfairLock<TimeInterval?>(initialState: nil)

        action.async {
            try? held.press("cmd down", release: "cmd up")
            stalled.signal()
            // Model a synchronous AX lookup. Main-actor cleanup cannot run before it returns.
            Thread.sleep(forTimeInterval: 0.18)
            baseline.withLock { $0 = ProcessInfo.processInfo.systemUptime }
            try? held.press("late down", release: "late up")
            held.finish()
            finished.signal()
        }
        try #require(stalled.wait(timeout: .now() + 2) == .success)
        let detectedAt = ProcessInfo.processInfo.systemUptime
        takeover.async {
            let at = held.finish(since: detectedAt)
            releaseTime.withLock { $0 = at }
        }
        try #require(finished.wait(timeout: .now() + 2) == .success)
        #expect(events.withLock { $0 } == ["cmd down", "cmd up"])
        let elapsed = try #require(releaseTime.withLock { $0 }) - detectedAt
        let blocked = baseline.withLock { $0 } - detectedAt
        print("Takeover simulation: synthetic release \(elapsed * 1000) ms, blocked cleanup \(blocked * 1000) ms")
        #expect(elapsed >= 0 && elapsed < blocked)
    }

    @Test func interruptedChordOnlyReleasesRemainingKeys() throws {
        let chord = try KeyChord(["cmd", "shift", "z"])
        for count in 0...chord.strokes.count {
            let events = OSAllocatedUnfairLock(initialState: [KeyChord.Stroke]())
            let held = HeldInput<KeyChord.Stroke>(interrupted: { false }) { event in events.withLock { $0.append(event) } }
            for (i, stroke) in chord.strokes.prefix(count).enumerated() {
                if stroke.isDown { try held.press(stroke, release: chord.strokes[chord.strokes.count - 1 - i]) }
                else { try held.lift() }
            }
            let releasedAt = held.finish()
            #expect((releasedAt == nil) == (count == 0))
            #expect(held.finish() == releasedAt)
            #expect(events.withLock { $0 } == Array(chord.strokes.prefix(count)) + chord.releaseStrokes(afterPosting: count))
        }
    }

    @Test func takeoverIgnoresEarlierReleasesAndUnpostedInput() throws {
        let held = HeldInput<String>(interrupted: { false }) { _ in }
        try held.press("down", release: "up")
        try held.lift()
        let released = try #require(held.finish())
        #expect(held.finish(since: released.nextUp) == nil)

        let blocked = HeldInput<String>(interrupted: { true }) { _ in Issue.record("unexpected event") }
        #expect(throws: HeldInput<String>.Interrupted.self) { try blocked.press("down", release: "up") }
        #expect(blocked.finish() == nil)
    }

    @Test func dragOnlyReleasesAtLastPostedPosition() throws {
        let events = OSAllocatedUnfairLock(initialState: [String]())
        let interrupted = OSAllocatedUnfairLock(initialState: false)
        let held = HeldInput<String>(interrupted: { interrupted.withLock { $0 } }) { event in events.withLock { $0.append(event) } }
        try held.press("down", release: "up at start")
        try held.drag("move", release: "up at move")
        interrupted.withLock { $0 = true }
        #expect(throws: HeldInput<String>.Interrupted.self) { try held.drag("late move", release: "late up") }
        held.finish()
        interrupted.withLock { $0 = false }
        #expect(throws: HeldInput<String>.Interrupted.self) { try held.press("late down", release: "late up") }
        #expect(events.withLock { $0 } == ["down", "move", "up at move"])
    }

    @Test(arguments: [true, false])
    func cancelDuringModifiersOrBetweenClicks(betweenClicks: Bool) async throws {
        let events = OSAllocatedUnfairLock(initialState: [String]())
        let held = HeldInput<String>(interrupted: { false }) { event in events.withLock { $0.append(event) } }
        let task = Task { @MainActor in
            try await held.run { input in
                try input.press("down", release: "up")
                if betweenClicks { try input.lift() }
                else { try input.press("shift down", release: "shift up") }
                withUnsafeCurrentTask { $0?.cancel() }
                #expect(events.withLock { $0.last } == "up")
                try input.press("late down", release: "late up")
            }
        }
        await #expect(throws: CancellationError.self) { try await task.value }
        let expected = betweenClicks ? ["down", "up"] : ["down", "shift down", "shift up", "up"]
        #expect(events.withLock { $0 } == expected)
    }

    @Test @MainActor func interruptedGestureCannotReportSuccessAfterQuietPeriod() async {
        let held = HeldInput<String>(interrupted: { false }) { _ in }
        await #expect(throws: HeldInput<String>.Interrupted.self) {
            try await held.run { input in
                try input.press("down", release: "up")
                input.finish()
            }
        }
    }

    @Test func racingCleanupAndNormalReleaseAlwaysLiftOnce() throws {
        for _ in 0..<200 {
            let events = OSAllocatedUnfairLock(initialState: [String]())
            let held = HeldInput<String>(interrupted: { false }) { event in events.withLock { $0.append(event) } }
            try held.press("down", release: "up")
            DispatchQueue.concurrentPerform(iterations: 4) { i in
                if i == 0 { try? held.lift() }
                else { held.finish() }
            }
            #expect(events.withLock { $0 } == ["down", "up"])
        }
    }
}
