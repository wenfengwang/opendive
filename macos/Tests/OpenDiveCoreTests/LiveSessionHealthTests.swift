import Testing
@testable import OpenDiveCore

@Suite("Live response watchdog")
struct LiveResponseWatchdogTests {
    @Test func reportsOnceWhenNothingArrivesAfterTheUserStops() {
        var watchdog = LiveResponseWatchdog(timeout: 15)
        watchdog.userSpeechEnded(at: 100)
        #expect(watchdog.deadline == 115)
        #expect(watchdog.isOverdue(at: 114.9) == false)
        #expect(watchdog.isOverdue(at: 115) == true)
        #expect(watchdog.isOverdue(at: 130) == false)
        #expect(watchdog.deadline == nil)
    }

    @Test func anyServiceEventDisarms() {
        var watchdog = LiveResponseWatchdog(timeout: 15)
        watchdog.userSpeechEnded(at: 100)
        watchdog.serviceEventReceived()
        #expect(watchdog.isOverdue(at: 200) == false)
    }

    @Test func speakingAgainDisarmsAndTheNextStopRearms() {
        var watchdog = LiveResponseWatchdog(timeout: 15)
        watchdog.userSpeechEnded(at: 100)
        watchdog.userSpeechStarted()
        #expect(watchdog.isOverdue(at: 120) == false)
        watchdog.userSpeechEnded(at: 120)
        #expect(watchdog.isOverdue(at: 134) == false)
        #expect(watchdog.isOverdue(at: 135) == true)
    }

    @Test func resetDisarms() {
        var watchdog = LiveResponseWatchdog(timeout: 15)
        watchdog.userSpeechEnded(at: 0)
        watchdog.reset()
        #expect(watchdog.isOverdue(at: 100) == false)
    }

    @Test func isIdleBeforeTheUserSpeaks() {
        var watchdog = LiveResponseWatchdog(timeout: 15)
        #expect(watchdog.isOverdue(at: 1000) == false)
    }
}

@Suite("Live video watchdog")
struct LiveVideoWatchdogTests {
    @Test func stallsWhenFramesArePushedButNoneEncoded() {
        var watchdog = LiveVideoWatchdog(grace: 5, minimumFrames: 5)
        #expect(watchdog.observe(framesPushed: 10, framesEncoded: 0, at: 100) == .waiting)
        #expect(watchdog.observe(framesPushed: 30, framesEncoded: 0, at: 104.9) == .waiting)
        #expect(watchdog.observe(framesPushed: 40, framesEncoded: 0, at: 105) == .stalled)
    }

    @Test func graceStartsAtTheFirstPushedFrame() {
        var watchdog = LiveVideoWatchdog(grace: 5, minimumFrames: 5)
        #expect(watchdog.observe(framesPushed: 0, framesEncoded: 0, at: 100) == .waiting)
        #expect(watchdog.observe(framesPushed: 0, framesEncoded: 0, at: 110) == .waiting)
        #expect(watchdog.observe(framesPushed: 6, framesEncoded: 0, at: 112) == .waiting)
        #expect(watchdog.observe(framesPushed: 9, framesEncoded: 0, at: 117) == .stalled)
    }

    @Test func needsEnoughFramesBeforeStalling() {
        var watchdog = LiveVideoWatchdog(grace: 5, minimumFrames: 5)
        #expect(watchdog.observe(framesPushed: 1, framesEncoded: 0, at: 100) == .waiting)
        #expect(watchdog.observe(framesPushed: 3, framesEncoded: 0, at: 120) == .waiting)
    }

    @Test func encodedFramesMeanHealthy() {
        var watchdog = LiveVideoWatchdog(grace: 5, minimumFrames: 5)
        #expect(watchdog.observe(framesPushed: 10, framesEncoded: 0, at: 100) == .waiting)
        #expect(watchdog.observe(framesPushed: 20, framesEncoded: 3, at: 102) == .healthy)
    }

    @Test func unknownEncoderCountNeverStalls() {
        var watchdog = LiveVideoWatchdog(grace: 5, minimumFrames: 5)
        #expect(watchdog.observe(framesPushed: 10, framesEncoded: nil, at: 100) == .waiting)
        #expect(watchdog.observe(framesPushed: 50, framesEncoded: nil, at: 200) == .waiting)
    }
}

@Suite("Live reconnect policy")
struct LiveReconnectPolicyTests {
    @Test func backsOffThenGivesUp() {
        var policy = LiveReconnectPolicy(delays: [1, 2, 4], stableAfter: 60)
        #expect(policy.nextDelay(at: 0) == 1)
        #expect(policy.attempt == 1)
        #expect(policy.nextDelay(at: 1) == 2)
        #expect(policy.nextDelay(at: 3) == 4)
        #expect(policy.attempt == 3)
        #expect(policy.nextDelay(at: 7) == nil)
    }

    @Test func quickFailuresAfterReconnectingKeepCounting() {
        var policy = LiveReconnectPolicy(delays: [1, 2, 4], stableAfter: 60)
        _ = policy.nextDelay(at: 0)
        policy.connected(at: 1)
        #expect(policy.nextDelay(at: 10) == 2)
    }

    @Test func aStableConnectionEarnsAFreshBudget() {
        var policy = LiveReconnectPolicy(delays: [1, 2, 4], stableAfter: 60)
        _ = policy.nextDelay(at: 0)
        _ = policy.nextDelay(at: 1)
        policy.connected(at: 3)
        #expect(policy.nextDelay(at: 63) == 1)
        #expect(policy.attempt == 1)
    }

    @Test func resetStartsOver() {
        var policy = LiveReconnectPolicy(delays: [1], stableAfter: 60)
        _ = policy.nextDelay(at: 0)
        policy.reset()
        #expect(policy.nextDelay(at: 1) == 1)
    }
}

@Suite("Live command ledger")
struct LiveCommandLedgerTests {
    @Test func reportsOnlyCommandsIssuedOnTheCurrentConnection() {
        var ledger = LiveCommandLedger()
        ledger.issued("a")
        ledger.issued("b")
        #expect(ledger.resolve("a") == true)
        #expect(ledger.resolve("a") == false)
        #expect(ledger.resolve("unknown") == false)
        ledger.reset()
        #expect(ledger.resolve("b") == false)
    }
}
