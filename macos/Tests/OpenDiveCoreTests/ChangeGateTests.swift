import Testing
@testable import OpenDiveCore

@Suite("Change gate")
struct ChangeGateTests {
    static let count = 64 * 40
    let dark = [UInt8](repeating: 10, count: count)
    let light = [UInt8](repeating: 200, count: count)

    @Test func firstFrameIsAlwaysSent() {
        var gate = ChangeGate()
        #expect(send(&gate, thumbnail: dark, now: 0, force: false))
    }

    @Test func unchangedScreenIsNotResent() {
        var gate = ChangeGate()
        _ = gate.shouldSend(thumbnail: dark, now: 0, force: false)
        #expect(!send(&gate, thumbnail: dark, now: 2, force: false))
        #expect(!send(&gate, thumbnail: dark, now: 5, force: false))
    }

    @Test func changedScreenIsSent() {
        var gate = ChangeGate()
        _ = gate.shouldSend(thumbnail: dark, now: 0, force: false)
        #expect(send(&gate, thumbnail: light, now: 1.5, force: false))
    }

    @Test func tinyChangesStayBelowThreshold() {
        var gate = ChangeGate()
        _ = gate.shouldSend(thumbnail: dark, now: 0, force: false)
        // A blinking caret: a handful of pixels change.
        var caret = dark
        for i in 0..<20 { caret[i] = 250 }
        #expect(!send(&gate, thumbnail: caret, now: 2, force: false))
    }

    @Test func slowDriftIsComparedToTheLastSentFrame() {
        var gate = ChangeGate()
        _ = gate.shouldSend(thumbnail: dark, now: 0, force: false)
        // Each step stays below the threshold, but the drift from the last sent frame accumulates.
        #expect(!send(&gate, thumbnail: [UInt8](repeating: 11, count: Self.count), now: 1.5, force: false))
        #expect(send(&gate, thumbnail: [UInt8](repeating: 13, count: Self.count), now: 3, force: false))
    }

    @Test func neverMoreThanOncePerSecondUnlessForced() {
        var gate = ChangeGate()
        _ = gate.shouldSend(thumbnail: dark, now: 0, force: false)
        #expect(!send(&gate, thumbnail: light, now: 0.5, force: false))
        #expect(send(&gate, thumbnail: light, now: 1.0, force: false))
    }

    @Test func forceAlwaysSends() {
        var gate = ChangeGate()
        _ = gate.shouldSend(thumbnail: dark, now: 0, force: false)
        #expect(send(&gate, thumbnail: dark, now: 0.1, force: true))
        #expect(send(&gate, thumbnail: dark, now: 0.2, force: true))
    }

    @Test func forcedFrameResetsTheRateLimit() {
        var gate = ChangeGate()
        _ = gate.shouldSend(thumbnail: dark, now: 0, force: false)
        _ = gate.shouldSend(thumbnail: dark, now: 5, force: true)
        #expect(!send(&gate, thumbnail: light, now: 5.5, force: false))
    }

    @Test func heartbeatEveryTenSeconds() {
        var gate = ChangeGate()
        _ = gate.shouldSend(thumbnail: dark, now: 0, force: false)
        #expect(!send(&gate, thumbnail: dark, now: 9.9, force: false))
        #expect(send(&gate, thumbnail: dark, now: 10, force: false))
        #expect(!send(&gate, thumbnail: dark, now: 11, force: false))
    }

    @Test func thumbnailOfADifferentSizeCountsAsChanged() {
        var gate = ChangeGate()
        _ = gate.shouldSend(thumbnail: dark, now: 0, force: false)
        #expect(send(&gate, thumbnail: [UInt8](repeating: 10, count: 100), now: 2, force: false))
    }

    @Test func customThreshold() {
        var gate = ChangeGate(threshold: 50)
        _ = gate.shouldSend(thumbnail: dark, now: 0, force: false)
        #expect(!send(&gate, thumbnail: [UInt8](repeating: 50, count: Self.count), now: 2, force: false))
    }

    private func send(_ gate: inout ChangeGate, thumbnail: [UInt8], now: Double, force: Bool) -> Bool {
        gate.shouldSend(thumbnail: thumbnail, now: now, force: force)
    }
}
