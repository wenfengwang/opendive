import AVFoundation
import OpenDiveCore
import os

/// What OpenDive is playing and when it will be heard, shared by the voice (which writes it) and
/// the listener (which uses it to tell OpenDive's echo from the user).
final class PlaybackReference: Sendable {
    /// Around each microphone frame, how far back and ahead to look for playback. Covers the
    /// output latency, the trip through the room and the echo canceller's own delay.
    static let lookBack: TimeInterval = 0.25
    static let lookAhead: TimeInterval = 0.05

    private let levels = OSAllocatedUnfairLock(initialState: PlaybackLevels())

    /// Records a mono buffer that starts being heard at `start` (host clock seconds).
    func record(_ buffer: AVAudioPCMBuffer, startingAt start: TimeInterval, isCurrent: @Sendable () -> Bool) {
        guard let channel = buffer.floatChannelData?[0] else { return }
        let samples = Array(UnsafeBufferPointer(start: channel, count: Int(buffer.frameLength)))
        let rate = buffer.format.sampleRate
        levels.withLock {
            guard isCurrent() else { return }
            $0.record(samples, sampleRate: rate, startingAt: start)
        }
    }

    /// Playback stopped at `time`.
    func cancel(after time: TimeInterval) {
        levels.withLock { $0.cancel(after: time) }
    }

    /// The loudest playback around a microphone frame that ended at `time`, or nil for none.
    func level(near time: TimeInterval) -> Double? {
        levels.withLock { $0.peak(from: time - Self.lookBack, to: time + Self.lookAhead) }
    }
}
