import Foundation

/// The level of everything OpenDive plays, by when it will be heard, so the voice activity
/// detector can tell its echo from the user.
///
/// Levels are kept per 20 ms slot on the host clock (`ProcessInfo.systemUptime`) for the last few
/// seconds. Times are when audio is expected to leave the speaker; the detector looks at a window
/// around each microphone frame wide enough to cover the output and room delay.
public struct PlaybackLevels: Sendable {
    public let slot: TimeInterval
    public let history: TimeInterval
    private var slots: [(start: TimeInterval, level: Double)] = []

    public init(slot: TimeInterval = 0.02, history: TimeInterval = 5) {
        self.slot = slot
        self.history = history
    }

    /// Records mono samples that start playing at `start`.
    public mutating func record(_ samples: [Float], sampleRate: Double, startingAt start: TimeInterval) {
        let length = max(1, Int((slot * sampleRate).rounded()))
        var offset = 0
        while offset < samples.count {
            let end = min(offset + length, samples.count)
            let level = VoiceActivityDetector.level(of: Array(samples[offset..<end]))
            slots.append((start + Double(offset) / sampleRate, level))
            offset = end
        }
        slots.removeAll { $0.start < start - history }
    }

    /// Playback was stopped at `time`: nothing scheduled after it will be heard.
    public mutating func cancel(after time: TimeInterval) {
        slots.removeAll { $0.start > time }
    }

    /// The loudest slot starting in `from...to`, or nil when nothing was playing then.
    public func peak(from: TimeInterval, to: TimeInterval) -> Double? {
        var peak: Double?
        for entry in slots.reversed() {
            if entry.start < from - slot { break }
            if entry.start + slot > from, entry.start <= to {
                peak = max(peak ?? -.infinity, entry.level)
            }
        }
        return peak
    }
}
