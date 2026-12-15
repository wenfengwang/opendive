import Foundation

/// Everything the user said from speech start to speech end.
public struct Utterance: Equatable, Sendable {
    public var pcm16: Data
    public var sampleRate: Double

    public init(pcm16: Data, sampleRate: Double = PCM16.sampleRate) {
        self.pcm16 = pcm16
        self.sampleRate = sampleRate
    }

    public var duration: TimeInterval { PCM16.duration(ofBytes: pcm16.count, sampleRate: sampleRate) }
    public var wav: Data { WAV.encode(pcm16: pcm16, sampleRate: Int(sampleRate)) }
}

/// Keeps the audio of the utterance in progress.
///
/// Between utterances it holds the last `preRoll` seconds, because speech is only detected about
/// 120 ms after it starts; `begin()` keeps that lead-in so the first syllable is not cut. `end()`
/// returns the whole utterance.
public struct UtteranceRecorder: Sendable {
    public let sampleRate: Double
    private let preRollBytes: Int
    private let maximumBytes: Int

    private var preRoll = Data()
    private var recording: Data?

    public init(
        sampleRate: Double = PCM16.sampleRate,
        preRoll: TimeInterval = 0.3,
        maximumDuration: TimeInterval = 120
    ) {
        self.sampleRate = sampleRate
        preRollBytes = Int((preRoll * sampleRate).rounded()) * 2
        maximumBytes = max(2, Int((maximumDuration * sampleRate).rounded()) * 2)
    }

    public var isRecording: Bool { recording != nil }

    /// The utterance is as long as allowed; further audio is dropped until it ends.
    public var hasReachedLimit: Bool { (recording?.count ?? 0) >= maximumBytes }

    /// Adds microphone samples.
    public mutating func append(_ samples: [Float]) {
        let pcm = PCM16.encode(samples)
        guard let recorded = recording?.count else {
            preRoll.append(pcm)
            if preRoll.count > preRollBytes { preRoll = Data(preRoll.suffix(preRollBytes)) }
            return
        }
        // Mutated in place through the optional, so the buffer is never copied.
        recording?.append(pcm.prefix(max(0, maximumBytes - recorded)))
    }

    /// Speech started: recording begins with the pre-roll.
    public mutating func begin() {
        guard recording == nil else { return }
        recording = preRoll
        preRoll = Data()
    }

    /// Speech ended. `trimmingTrailing` seconds of silence that confirmed the end are dropped.
    public mutating func end(trimmingTrailing: TimeInterval = 0) -> Utterance? {
        guard let current = recording else { return nil }
        recording = nil
        let trim = min(current.count, Int((max(0, trimmingTrailing) * sampleRate).rounded()) * 2)
        return Utterance(pcm16: Data(current.prefix(current.count - trim)), sampleRate: sampleRate)
    }

    /// Drops the utterance in progress (a false start). Pre-roll starts filling again.
    public mutating func cancel() {
        preRoll = Data()
        recording = nil
    }
}
